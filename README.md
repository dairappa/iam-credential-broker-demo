# AWS IAM Credential Broker — OAuth (M2M) MVP デモ

IAM Credential Broker（プレビュー）の OAuth クライアント認証（machine-to-machine）フローを、
**Amazon Cognito を OAuth 認可サーバーとして** 全部 AWS アカウント内で完結させる最小デモ。
外部 IdP の新規登録は不要。

## 何が見えるか

1. アプリは client_secret を**持たない**。コードにも環境変数にも秘密は無い
2. アプリは自分の IAM ロールの認証情報で `credentialbroker:GetOAuthToken` を叩き、
   短命のアクセストークン（JWT）だけを受け取る
3. Broker が Cognito へ client_credentials でトークンを取りに行き、キャッシュする
   （client_secret は Broker 側で Secrets Manager に保管）
4. 受け取ったトークンで JWT 認証付きの API（API Gateway + Lambda）を呼ぶ
5. **権限のない IAM ロールからは AccessDenied** になる（IAM で統制できる）
6. **1 つの OAuth 資格情報を複数の IAM ロールで共有できる**（許可されたロールはどれでも引ける）

## 構成

```
[demo app (Python/boto3)]
   |  ① GetOAuthToken (SigV4, IAMロール)
   v
[IAM Credential Broker] -- ② client_credentials (secret は Secrets Manager 保管) --> [Cognito User Pool]
   |  ③ 短命 JWT を返す                                                              (resource server scope:
   v                                                                                demo-api/read)
[demo app] -- ④ Bearer JWT --> [API Gateway HTTP API (JWT authorizer)] --> [Lambda]
```

## ファイル

- `setup.py` — Cognito / Broker / IAM ロール / API を一括作成し、`demo-state.json` に結果を書く
- `app.py` — デモ本体。IAM ロールの認証情報でトークンを取得し、API を呼ぶ
- `handler.py` — API の先の Lambda ハンドラ（トークンのクレームをそのまま返す）
- `teardown.py` — 作成したリソースを削除する
- `demo-state.json` — setup の出力（ARN・URL 等。秘密は含まない）

## 前提

- リージョン: ap-northeast-1（`AWS_REGION` で変更可）
- boto3 >= 1.44（`credentialbroker` / `credentialbroker-control` を含む）
- 実行する IAM 主体に、Cognito / Credential Broker / IAM ロール作成 / API Gateway / Lambda の権限
  （検証用アカウントで管理者権限が手軽）

## 手順

```bash
pip install boto3          # 1.44 以上
python setup.py            # リソース作成（数分）
python app.py --role allowed-a   # 成功：トークン取得 → API 200
python app.py --role allowed-b   # 成功：別のロールでも同じ資格情報を共有できる
python app.py --role denied      # AccessDenied（credentialbroker:GetOAuthToken が無い）
python teardown.py         # 後片付け
```

`app.py --role ...` は `demo-state.json` のロール ARN を引き、
実行中の認証情報で `sts:AssumeRole` してからそのロールとして動く。

## 注意

- プレビュー機能のため、API の細部は変わりうる
- Cognito の app client secret は setup スクリプトが Cognito から取得し、
  そのまま Broker の provider 作成に渡す（チャットやファイルには残さない）
