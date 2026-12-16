"""An index that answers "what are the newest items?" without reading the whole table.

Items with a "feed" attribute are in the index, sorted by timestamp. Readings always have one. Alerts have one only
while they are active, so the index holds nothing else.

All items of a feed share one partition, which takes about 1,000 writes per second on AWS. More would need a feed per
day or per node.
"""
from __future__ import annotations

import time

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

INDEX = "newest"
ATTRIBUTES = [{"AttributeName": "feed", "AttributeType": "S"}, {"AttributeName": "timestamp", "AttributeType": "S"}]
DEFINITION = {
    "IndexName": INDEX,
    "KeySchema": [{"AttributeName": "feed", "KeyType": "HASH"}, {"AttributeName": "timestamp", "KeyType": "RANGE"}],
    "Projection": {"ProjectionType": "ALL"},
}


def query_newest(table, feed: str, limit: int) -> list[dict]:
    items, more = [], {}
    while len(items) < limit:
        response = table.query(
            IndexName=INDEX,
            KeyConditionExpression=Key("feed").eq(feed),
            ScanIndexForward=False,
            Limit=limit - len(items),
            **more,
        )
        items.extend(response["Items"])
        if "LastEvaluatedKey" not in response:
            break
        more = {"ExclusiveStartKey": response["LastEvaluatedKey"]}
    return items


def create_table(resource, name: str, key: str, feed: str, only=None) -> None:
    """Creates the table with the index, or adds the index to a table from an earlier version."""
    client = resource.meta.client
    try:
        client.create_table(
            TableName=name,
            KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}, *ATTRIBUTES],
            GlobalSecondaryIndexes=[DEFINITION],
            BillingMode="PAY_PER_REQUEST",
        )
        return
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceInUseException":
            raise
    if not _index_status(client, name):
        _add_feed(resource.Table(name), key, feed, only)
        try:
            client.update_table(
                TableName=name, AttributeDefinitions=ATTRIBUTES, GlobalSecondaryIndexUpdates=[{"Create": DEFINITION}]
            )
        except ClientError:
            if not _index_status(client, name):     # otherwise another process was faster
                raise
    for _ in range(60):
        if _index_status(client, name) == "ACTIVE":
            return
        time.sleep(0.5)
    raise RuntimeError(f"the index of {name} is not ready")


def _index_status(client, name: str) -> str | None:
    indexes = client.describe_table(TableName=name)["Table"].get("GlobalSecondaryIndexes", [])
    return next((index["IndexStatus"] for index in indexes if index["IndexName"] == INDEX), None)


def _add_feed(table, key: str, feed: str, only) -> None:
    condition = Attr("feed").not_exists()
    arguments = {"FilterExpression": condition & only if only else condition}
    while True:
        response = table.scan(**arguments)
        for item in response["Items"]:
            table.update_item(
                Key={key: item[key]}, UpdateExpression="SET feed = :feed", ExpressionAttributeValues={":feed": feed}
            )
        if "LastEvaluatedKey" not in response:
            return
        arguments["ExclusiveStartKey"] = response["LastEvaluatedKey"]
