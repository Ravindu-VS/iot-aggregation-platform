"""Runs the serverless version without an AWS account, and serves it on http://localhost:8090.

The functions run in the official AWS Lambda image. An emulator (moto) creates the tables, queues and bucket from
deploy/aws/template.yaml. This script stands in for the two parts of AWS between them: API Gateway (HTTP to function)
and the SQS trigger (queue to function). It needs Docker, "sam build" and requirements-dev.txt.

    python scripts/test_lambda.py python scripts/load_test.py --url http://localhost:8090 --api "" --seconds 30

Everything after the script name is the command to run against it. Its exit code is the result.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import boto3
import yaml
from moto.server import ThreadedMotoServer

ROOT = Path(__file__).resolve().parent.parent
IMAGE = os.getenv("LAMBDA_IMAGE", "public.ecr.aws/lambda/python:3.12")
KEY = os.getenv("DEVICE_API_KEY", "only-for-this-test")
EMULATOR = "http://127.0.0.1:5555"
DATA_TYPES = {"AWS::DynamoDB::Table", "AWS::SQS::Queue", "AWS::S3::Bucket"}


class Template(yaml.SafeLoader):
    """Reads the short forms of CloudFormation, such as !Ref and !Sub."""


def short_form(loader: Template, suffix: str, node: yaml.Node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
        if suffix == "GetAtt":
            return {"Fn::GetAtt": value.split(".", 1)}
        return {"Ref" if suffix == "Ref" else f"Fn::{suffix}": value}
    return {f"Fn::{suffix}": loader.construct_sequence(node, deep=True)}


Template.add_multi_constructor("!", short_form)


def create_data_resources() -> tuple[dict, dict]:
    """Creates what the template defines, except the functions, and returns their names and the function settings."""
    template = yaml.load((ROOT / "deploy/aws/template.yaml").read_text(), Template)  # noqa: S506
    data = {name: r for name, r in template["Resources"].items() if r["Type"] in DATA_TYPES}
    aws = {"endpoint_url": EMULATOR, "region_name": "us-east-1"}
    cloudformation = boto3.client("cloudformation", **aws)
    cloudformation.create_stack(StackName="iot-test", TemplateBody=json.dumps({"Resources": data}))
    found = cloudformation.describe_stack_resources(StackName="iot-test")["StackResources"]
    names = {r["LogicalResourceId"]: r["PhysicalResourceId"] for r in found}
    if missing := set(data) - set(names):
        raise SystemExit(f"The emulator did not create {missing}")
    variables = template["Globals"]["Function"]["Environment"]["Variables"]
    settings = {k: names.get(v["Ref"], KEY) if isinstance(v, dict) else v for k, v in variables.items()}
    return settings, aws


def docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=False, stdout=subprocess.DEVNULL if args[0] != "logs" else None)


class Function:
    """One Lambda container. Like the real service, a container handles one request at a time."""

    def __init__(self, name: str, port: int, settings: dict):
        self.port, self.lock, self.name = port, threading.Lock(), f"lambda-{name.lower()}"
        code = ROOT / f"deploy/aws/.aws-sam/build/{name}"
        module = {"ApiFunction": "api", "WorkerFunction": "worker"}[name]
        environment = settings | {
            "AWS_ENDPOINT_URL": EMULATOR,
            "AWS_DEFAULT_REGION": "us-east-1",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "AWS_LAMBDA_FUNCTION_MEMORY_SIZE": "512",
        }
        docker("rm", "-f", self.name)
        address = "127.0.0.1"
        docker(
            "run", "-d", "--name", self.name, "--network", "host", "--memory", "512m", "-v", f"{code}:/var/task:ro",
            *[part for name, value in environment.items() for part in ("-e", f"{name}={value}")],
            "--entrypoint", "/usr/local/bin/aws-lambda-rie", IMAGE,
            "--runtime-interface-emulator-address", f"{address}:{port}",
            "--runtime-api-address", f"{address}:{port + 100}",
            "/lambda-entrypoint.sh", f"{module}.lambda_handler.handler",
        )  # fmt: skip

    def invoke(self, event: dict) -> dict:
        with self.lock:
            for attempt in range(50):
                try:
                    connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=35)
                    connection.request("POST", "/2015-03-31/functions/function/invocations", json.dumps(event))
                    answer = json.loads(connection.getresponse().read() or "{}")
                    break
                except ConnectionError:         # the container is still starting
                    if attempt == 49:
                        raise
                    time.sleep(0.2)
        if "errorMessage" in answer:
            raise RuntimeError(answer["errorMessage"])
        return answer


def gateway(function: Function) -> type[BaseHTTPRequestHandler]:
    class Gateway(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle_any(self) -> None:
            parts = urlsplit(self.path)
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            event = {
                "httpMethod": self.command,
                "path": parts.path,
                "headers": dict(self.headers),
                "queryStringParameters": dict(parse_qsl(parts.query)) or None,
                "body": body or None,
                "isBase64Encoded": False,
            }
            try:
                answer = function.invoke(event)
            except Exception as error:  # noqa: BLE001 - API Gateway answers 502 to every failure of the function
                print("function failed:", error)
                answer = {"statusCode": 502, "headers": {}, "body": "{}"}
            data = answer.get("body", "").encode()
            self.send_response(answer["statusCode"])
            for name, value in answer.get("headers", {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = do_OPTIONS = handle_any  # noqa: N815

        def log_message(self, *_args) -> None:
            pass

    return Gateway


def queue_trigger(worker: Function, queue_url: str, aws: dict, stop: threading.Event) -> None:
    sqs = boto3.client("sqs", **aws)
    while not stop.is_set():
        for message in sqs.receive_message(QueueUrl=queue_url, WaitTimeSeconds=1).get("Messages", []):
            record = {"messageId": message["MessageId"], "body": message["Body"], "eventSource": "aws:sqs"}
            try:
                worker.invoke({"Records": [record]})
                sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
            except Exception as error:  # noqa: BLE001 - the queue delivers the message again
                print("worker failed:", error)


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    os.environ.update(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", DEVICE_API_KEY=KEY)  # noqa: S106
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    ThreadedMotoServer(ip_address="127.0.0.1", port=5555, verbose=False).start()
    settings, aws = create_data_resources()
    names = [v for k, v in settings.items() if k.endswith(("TABLE", "NAME", "URL"))]
    print("Created from deploy/aws/template.yaml:", *names, sep="\n  ")
    functions = []
    stop = threading.Event()
    try:
        functions = [Function("ApiFunction", 9100, settings), Function("WorkerFunction", 9300, settings)]
        trigger = (functions[1], settings["SQS_QUEUE_URL"], aws, stop)
        threading.Thread(target=queue_trigger, args=trigger, daemon=True).start()
        server = ThreadingHTTPServer(("127.0.0.1", 8090), gateway(functions[0]))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        result = subprocess.run(sys.argv[1:], check=False).returncode
        raw = boto3.client("s3", **aws).list_objects_v2(Bucket=settings["BUCKET_NAME"]).get("KeyCount", 0)
        print(f"raw readings in S3: {raw}")
        if result or not raw:
            for function in functions:
                docker("logs", "--tail", "40", function.name)
        return result or (0 if raw else 1)
    finally:
        stop.set()
        for function in functions:
            docker("rm", "-f", function.name)


if __name__ == "__main__":
    raise SystemExit(main())
