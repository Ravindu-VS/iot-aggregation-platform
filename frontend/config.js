// Empty: the dashboard calls /api on its own host, which nginx forwards to the API.
// scripts/deploy_cloud.ps1 writes the API Gateway address into the uploaded copy for the AWS deployment.
window.IOT_API_BASE_URL = '';
