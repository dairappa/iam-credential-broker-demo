#!/usr/bin/env python3
"""デモ本体: IAM ロールとして Credential Broker から OAuth トークンを取得し、
JWT 認証付き API を呼ぶ。client_secret はこのコードのどこにも無い。

使い方: python app.py --role allowed-a|allowed-b|denied
"""
import argparse
import base64
import json
import time
import urllib.request

import boto3
from botocore.exceptions import ClientError

state = json.load(open("demo-state.json"))
REGION = state["region"]


def jwt_claims(token: str) -> dict:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def assumed_session(role_key: str) -> boto3.session.Session:
    sts = boto3.client("sts", region_name=REGION)
    creds = sts.assume_role(
        RoleArn=state["roles"][role_key], RoleSessionName=f"cb-demo-{role_key}"
    )["Credentials"]
    return boto3.session.Session(
        region_name=REGION,
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="allowed-a", choices=list(state["roles"]))
    args = ap.parse_args()

    sess = assumed_session(args.role)
    who = sess.client("sts").get_caller_identity()["Arn"]
    print(f"[1] 実行中の IAM 主体: {who}")

    broker = sess.client("credentialbroker")
    try:
        res = broker.get_o_auth_token(
            credentialProviderArn=state["provider_arn"],
            grantType="CLIENT_CREDENTIALS",
            scopes=[state["scope"]],
        )
    except ClientError as e:
        err = e.response["Error"]
        print(f"[2] GetOAuthToken 失敗: {err['Code']} - {err['Message']}")
        if "credentialbroker:GetOAuthToken" in err["Message"]:
            print("    -> このロールには credentialbroker:GetOAuthToken の許可が無い")
        elif "secretsmanager:GetSecretValue" in err["Message"]:
            print("    -> Broker が読む client secret への GetSecretValue 許可が要る")
        elif "External IdP" in err["Message"]:
            print("    -> 外部 IdP（Cognito）側がトークン要求を拒否した")
        return
    token = res["accessToken"]
    claims = jwt_claims(token)
    left = int(claims["exp"] - time.time())
    print("[2] GetOAuthToken 成功。トークンのクレーム:")
    print(f"    iss (発行者) : {claims.get('iss')}")
    print(f"    client_id    : {claims.get('client_id')}")
    print(f"    scope        : {claims.get('scope')}")
    print(f"    token_use    : {claims.get('token_use')} / 有効期限まで約 {left} 秒")

    req = urllib.request.Request(
        state["api_url"], headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(req) as r:
            body = json.loads(r.read())
        print(f"[3] API 呼び出し成功 (HTTP 200): {json.dumps(body, ensure_ascii=False)}")
    except urllib.error.HTTPError as e:
        print(f"[3] API 呼び出し失敗: HTTP {e.code} {e.read().decode()[:200]}")


if __name__ == "__main__":
    main()
