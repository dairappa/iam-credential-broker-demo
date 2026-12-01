#!/usr/bin/env python3
"""setup.py が作ったリソースを削除する。"""
import json

import boto3
from botocore.exceptions import ClientError

state = json.load(open("demo-state.json"))
REGION = state["region"]
session = boto3.session.Session(region_name=REGION)
cognito = session.client("cognito-idp")
broker_ctl = session.client("credentialbroker-control")
iam = session.client("iam")
lam = session.client("lambda")
apigw = session.client("apigatewayv2")


def ignore(fn, **kw):
    try:
        fn(**kw)
        print("deleted:", kw)
    except ClientError as e:
        print("skip:", e.response["Error"]["Code"], kw)


ignore(apigw.delete_api, ApiId=state["api_id"])
ignore(lam.delete_function, FunctionName="cb-demo-api")
for name in state["roles"]:
    rn = f"cb-demo-{name}"
    ignore(iam.delete_role_policy, RoleName=rn, PolicyName="get-token")
    ignore(iam.delete_role, RoleName=rn)
ignore(
    iam.detach_role_policy,
    RoleName="cb-demo-lambda-exec",
    PolicyArn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole",
)
ignore(iam.delete_role, RoleName="cb-demo-lambda-exec")

provider_id = state["provider_arn"].rsplit("/", 1)[-1]
ignore(broker_ctl.delete_credential_provider, credentialProviderId=provider_id)
ignore(
    broker_ctl.delete_credential_provider_pool,
    credentialProviderPoolId=state["broker_pool_id"],
)

pool_id = state["cognito_pool_id"]
domain = state["cognito_domain"].split("//")[1].split(".")[0]
ignore(cognito.delete_user_pool_domain, Domain=domain, UserPoolId=pool_id)
ignore(
    cognito.delete_user_pool_client,
    UserPoolId=pool_id,
    ClientId=state["cognito_client_id"],
)
ignore(cognito.delete_resource_server, UserPoolId=pool_id, Identifier="demo-api")
ignore(cognito.delete_user_pool, UserPoolId=pool_id)
print("teardown done")
