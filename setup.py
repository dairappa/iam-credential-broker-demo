#!/usr/bin/env python3
"""IAM Credential Broker OAuth(M2M) デモのセットアップ。

Cognito を OAuth 認可サーバーにし、Credential Broker の provider、
IAM ロール 3 種（許可 x2 / 拒否 x1）、JWT 認証付き API を作る。
結果は demo-state.json に書く（秘密は含まない）。
app client の secret は Cognito から取得して Broker へ直接渡す。
"""
import io
import json
import time
import zipfile

import boto3
from botocore.exceptions import ClientError

REGION = boto3.session.Session().region_name or "ap-northeast-1"
SCOPE = "demo-api/read"
STATE_FILE = "demo-state.json"

session = boto3.session.Session(region_name=REGION)
sts = session.client("sts")
cognito = session.client("cognito-idp")
broker_ctl = session.client("credentialbroker-control")
iam = session.client("iam")
lam = session.client("lambda")
apigw = session.client("apigatewayv2")

ACCOUNT = sts.get_caller_identity()["Account"]
SUFFIX = ACCOUNT[-6:]
state = {"region": REGION, "account": ACCOUNT}


def main():
    # --- Cognito: OAuth 認可サーバー ---
    pool = cognito.create_user_pool(PoolName="credential-broker-demo")["UserPool"]
    pool_id = pool["Id"]
    domain = f"cb-demo-{SUFFIX}"
    cognito.create_user_pool_domain(Domain=domain, UserPoolId=pool_id)
    cognito.create_resource_server(
        UserPoolId=pool_id,
        Identifier="demo-api",
        Name="Demo API",
        Scopes=[{"ScopeName": "read", "ScopeDescription": "read demo data"}],
    )
    client = cognito.create_user_pool_client(
        UserPoolId=pool_id,
        ClientName="broker-m2m-client",
        GenerateSecret=True,
        AllowedOAuthFlowsUserPoolClient=True,
        AllowedOAuthFlows=["client_credentials"],
        AllowedOAuthScopes=[SCOPE],
        SupportedIdentityProviders=["COGNITO"],
    )["UserPoolClient"]
    state.update(
        cognito_pool_id=pool_id,
        cognito_domain=f"https://{domain}.auth.{REGION}.amazoncognito.com",
        cognito_client_id=client["ClientId"],
        issuer=f"https://cognito-idp.{REGION}.amazonaws.com/{pool_id}",
        scope=SCOPE,
    )
    print(f"Cognito pool={pool_id} client={client['ClientId']}")

    # --- Credential Broker: pool + OAuth provider (Cognito テンプレート) ---
    cb_pool = broker_ctl.create_credential_provider_pool(name="demo-pool")
    cb_pool_id = cb_pool["credentialProviderPoolId"]
    state["broker_pool_id"] = cb_pool_id
    provider = broker_ctl.create_credential_provider(
        credentialProviderPoolIdentifier=cb_pool_id,
        name="cognito-m2m",
        providerConfigurationInput={
            "oauthConfiguration": {
                "allowedGrantTypes": ["CLIENT_CREDENTIALS"],
                "vendorConfigurationInput": {
                    "cognitoConfiguration": {
                        "userPoolId": pool_id,
                        "cognitoRegion": REGION,
                        "clientAuthenticationConfiguration": {
                            "clientId": client["ClientId"],
                            "clientSecret": {"clientSecret": client["ClientSecret"]},
                        },
                    }
                },
            }
        },
    )
    state["provider_arn"] = provider["credentialProviderArn"]
    print(f"Broker provider={provider['credentialProviderArn']} status={provider['status']}")

    # Broker は GetOAuthToken の裏で、呼び出し側の権限を使って Secrets Manager の
    # client secret を読みに戻る（2026-12-02 の実走で確認したプレビューの挙動）。
    # 許可ロールには、そのシークレットへの GetSecretValue も必要。
    sm = session.client("secretsmanager")
    short_id = provider["credentialProviderArn"].rstrip("/").split("/")[-1]
    secret_arn = None
    for s in sm.list_secrets(MaxResults=100)["SecretList"]:
        if s["Name"] == f"credentialbroker!{short_id}":
            secret_arn = s["ARN"]
            break
    state["broker_secret_arn"] = secret_arn
    print(f"Broker secret={secret_arn}")

    # --- IAM ロール: allowed-a / allowed-b (共有の実演) / denied ---
    trust = json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:root"},
                    "Action": "sts:AssumeRole",
                }
            ],
        }
    )
    policy_statements = [
        {
            "Effect": "Allow",
            "Action": "credentialbroker:GetOAuthToken",
            "Resource": provider["credentialProviderArn"],
        }
    ]
    if secret_arn:
        policy_statements.append(
            {
                "Effect": "Allow",
                "Action": "secretsmanager:GetSecretValue",
                "Resource": secret_arn,
            }
        )
    get_token_policy = json.dumps(
        {"Version": "2012-10-17", "Statement": policy_statements}
    )
    state["roles"] = {}
    for name, allowed in [("allowed-a", True), ("allowed-b", True), ("denied", False)]:
        role_name = f"cb-demo-{name}"
        role = iam.create_role(RoleName=role_name, AssumeRolePolicyDocument=trust)["Role"]
        if allowed:
            iam.put_role_policy(
                RoleName=role_name, PolicyName="get-token", PolicyDocument=get_token_policy
            )
        state["roles"][name] = role["Arn"]
        print(f"Role {role_name} allowed={allowed}")

    # --- 保護対象 API: Lambda + HTTP API (JWT authorizer) ---
    exec_role = iam.create_role(
        RoleName="cb-demo-lambda-exec",
        AssumeRolePolicyDocument=json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"Service": "lambda.amazonaws.com"},
                        "Action": "sts:AssumeRole",
                    }
                ],
            }
        ),
    )["Role"]
    iam.attach_role_policy(
        RoleName="cb-demo-lambda-exec",
        PolicyArn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole",
    )
    state["lambda_exec_role"] = exec_role["Arn"]
    time.sleep(10)  # ロールの伝播待ち

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("handler.py", open("handler.py").read())
    fn = lam.create_function(
        FunctionName="cb-demo-api",
        Runtime="python3.12",
        Role=exec_role["Arn"],
        Handler="handler.lambda_handler",
        Code={"ZipFile": buf.getvalue()},
    )
    state["lambda_arn"] = fn["FunctionArn"]

    api = apigw.create_api(Name="cb-demo-api", ProtocolType="HTTP")
    api_id = api["ApiId"]
    auth = apigw.create_authorizer(
        ApiId=api_id,
        AuthorizerType="JWT",
        Name="cognito-jwt",
        IdentitySource=["$request.header.Authorization"],
        JwtConfiguration={"Issuer": state["issuer"], "Audience": [client["ClientId"]]},
    )
    integ = apigw.create_integration(
        ApiId=api_id,
        IntegrationType="AWS_PROXY",
        IntegrationUri=fn["FunctionArn"],
        PayloadFormatVersion="2.0",
    )
    apigw.create_route(
        ApiId=api_id,
        RouteKey="GET /data",
        Target=f"integrations/{integ['IntegrationId']}",
        AuthorizationType="JWT",
        AuthorizerId=auth["AuthorizerId"],
    )
    apigw.create_stage(ApiId=api_id, StageName="$default", AutoDeploy=True)
    lam.add_permission(
        FunctionName="cb-demo-api",
        StatementId="apigw-invoke",
        Action="lambda:InvokeFunction",
        Principal="apigateway.amazonaws.com",
        SourceArn=f"arn:aws:execute-api:{REGION}:{ACCOUNT}:{api_id}/*/*",
    )
    state["api_id"] = api_id
    state["api_url"] = f"https://{api_id}.execute-api.{REGION}.amazonaws.com/data"
    print(f"API {state['api_url']}")

    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    print(f"wrote {STATE_FILE}")


if __name__ == "__main__":
    try:
        main()
    except ClientError as e:
        print("AWS error:", e.response["Error"]["Code"], e.response["Error"]["Message"])
        raise
