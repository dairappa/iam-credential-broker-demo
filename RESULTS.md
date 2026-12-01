# 実走結果（2026-12-02、ap-northeast-1、アカウント 211125720454）

`setup.py` で構築した環境に対して `app.py` を3ロールで実行し、想定どおりの結果を得た。

## 結果

| ロール | GetOAuthToken | API 呼び出し |
|---|---|---|
| cb-demo-allowed-a（許可） | 成功 | HTTP 200 |
| cb-demo-allowed-b（許可） | 成功 | HTTP 200 |
| cb-demo-denied（不許可） | AccessDenied（credentialbroker:GetOAuthToken） | — |

許可された2ロールのトークンは **client_id が完全一致**（`rl0l5f6p8bi5gds5oebo2cps3`、iss・scope `demo-api/read` も同一）。
つまり **1つの OAuth クレデンシャルを複数の IAM プリンシパルで共有できる**ことが実証された。
トークン自体は別物（有効期限の残り秒数が異なる）で、同じクレデンシャルから都度発行されている。

API の応答（両ロール共通）:

```json
{"message": "外部APIに届いたよ（JWT認証通過）", "token_scope": "demo-api/read",
 "token_client_id": "rl0l5f6p8bi5gds5oebo2cps3",
 "token_issuer": "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_lLqSuTgcn"}
```

## プレビューで踏んだ点（実走で確認した挙動）

1. **許可されたプリンシパルにも Secrets Manager の読み取りが要る。**
   GetOAuthToken の裏で、Broker は保管した client secret を **呼び出し側の権限で**
   Secrets Manager から読みに戻る。そのため許可ロールには
   `credentialbroker:GetOAuthToken` に加えて、Broker が作るシークレット
   （名前は `credentialbroker!<プロバイダ短縮ID>`）への
   `secretsmanager:GetSecretValue` が必要。setup.py は両方を付与する。
2. **grant type は大文字の enum。** `CLIENT_CREDENTIALS` / `TOKEN_EXCHANGE` /
   `AUTHORIZATION_CODE` / `JWT_AUTHORIZATION_GRANT`。小文字は検証エラーになる。
3. **Cognito 側のマスタースイッチ。** アプリクライアントの
   `AllowedOAuthFlowsUserPoolClient` が false だと、トークン要求は
   `invalid_grant` で落ちる。Broker 経由では「External IdP rejected (HTTP 400)」
   としか見えないので、切り分けには IdP を直接叩く必要があった。
4. **ListCredentialProviderPools の maxResults は 20 以下。** 一覧のキーは `items`。

## 残置リソース

デモ環境はアカウントに残してある（Cognito プール `ap-northeast-1_lLqSuTgcn`、
Broker プール `4bfdad9714444db1`、ロール4つ、Lambda/API）。
削除は `teardown.py`（要 `demo-state.json`）。
