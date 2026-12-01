import json


def lambda_handler(event, context):
    claims = (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(
            {
                "message": "外部 API に届いたよ（JWT 認証通過）",
                "token_scope": claims.get("scope"),
                "token_client_id": claims.get("client_id"),
                "token_issuer": claims.get("iss"),
            },
            ensure_ascii=False,
        ),
    }
