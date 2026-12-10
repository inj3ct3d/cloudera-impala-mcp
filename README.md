# Impala Per-User MCP for Cloudera AI Agent Studio

[cloudera/iceberg-mcp-server](https://github.com/cloudera/iceberg-mcp-server)는 `IMPALA_USER/IMPALA_PASSWORD`가 env로 **고정**되어 있어서,
Agent Studio에 배포하면 모든 사용자가 같은 LDAP 계정으로 쿼리합니다 → Ranger 사용자별 권한 적용 불가.

이 프로젝트는 **앱에 접속한 사용자 본인의 LDAP ID/PW**로 Impala 쿼리를 실행합니다.

## 왜 이런 구조인가

Agent Studio(소스 확인 결과)의 제약:
- MCP는 **stdio(`uvx`/`npx`)만 지원**, env는 배포 시점에 고정
- 배포된 workflow 앱 → model 호출 시 `kickoff_inputs`만 전달, **접속 사용자 정보는 전달하지 않음**

그래서 비밀번호를 env/프롬프트에 넣지 않고, **로그인 게이트웨이**가 비밀번호를 보관하고 LLM에는 **만료되는 세션 토큰만** 보이게 합니다.

```
 사용자 브라우저 (CAI SSO)
   │ ① ID/PW 로그인                       ┌─────────────────────────────┐
   ├────────────────────────────────────▶ │ Impala Login Gateway        │
   │ ② 세션 토큰 ius_xxx 발급              │  (CAI Application)          │
   │                                      │  - LDAP 검증 (Impala 접속)  │
   │ ③ workflow 입력에 토큰 + 질문         │  - PW는 메모리에만 암호화 보관│
   ▼                                      │  - 토큰→사용자로 쿼리 실행   │──▶ Impala / CDW
 Agent Studio 배포 앱 → Workflow Model    └─────────────▲───────────────┘     (Ranger: 사용자별 권한)
   └─ CrewAI Agent ── stdio ── run-server (이 MCP) ─────┘
                       tool(session_token, query)   ④ HTTPS + X-Gateway-Key
```

| 구성요소 | 위치 | 역할 |
|---|---|---|
| `impala_user_mcp.gateway` | CAI Application | 로그인 페이지, 토큰 발급, 사용자 계정으로 쿼리 실행 |
| `impala_user_mcp.mcp_server` (`run-server`) | Agent Studio MCP (uvx) | 인증정보 없음. 토큰+SQL을 게이트웨이로 전달 |

MCP tools: `whoami`, `list_databases`, `get_schema`, `describe_table`, `execute_query` (모두 `session_token` 인자 필수, read-only)

---

## 1. 로컬 데모 (클러스터 없이)

Mock Impala(sqlite): `alice`=sales만, `bob`=sales+hr 권한.

```bash
uv sync --extra gateway
uv run python scripts/demo_local.py      # 게이트웨이 + stdio MCP 실제 호출 경로 end-to-end
uv run pytest -q                          # 18 tests
```

결과 예시:
```
[alice  -> hr] Error (422): Query failed: AuthorizationException: User 'alice' does not have privileges to access: hr
[bob    -> hr] {"username": "bob", "columns": ["name", "salary"], "rows": [["Kim", 9000], ["Lee", 8500]], ...}
[bob   DROP] Error (400): Only read-only queries are allowed ...
```

로그인 화면을 브라우저로 보려면:
```bash
IMPALA_BACKEND=mock GATEWAY_SHARED_SECRET=demo uv run impala-gateway   # http://127.0.0.1:8090
```

---

## 2. CAI 배포

### 2-0. 코드 준비
이 폴더를 **사내 Git**(GitHub Enterprise / GitLab 등, CAI 클러스터에서 접근 가능한 곳)에 push 합니다.
Agent Studio가 `uvx --from git+https://...`로 설치합니다.

### 2-1. 게이트웨이 CAI Application 생성
**Agent Studio가 설치된 프로젝트**의 `/home/cdsw/impala-per-user-mcp`에 코드를 올리고 Application을 만듭니다.
코드를 올리는 방법은 git clone, 또는 Files → Upload로 zip을 올린 뒤 `unzip`입니다 (2-2 Option 2와 같은 폴더를 같이 쓰면 됩니다).
(workflow pod가 `CDSW_APIV2_KEY`로 이 앱을 호출하므로, 같은 프로젝트가 가장 간단합니다.)

| 항목 | 값 |
|---|---|
| Name / Subdomain | `impala-login` |
| Script | `impala-per-user-mcp/cai/launch_gateway.py` |
| Runtime | Python 3.10+ (Workbench), 1 vCPU / 2 GB |
| Allow Unauthenticated Access | **끄기** (CAI SSO + `Remote-User` 헤더 사용) |

Environment variables:

| 변수 | 예시 | 설명 |
|---|---|---|
| `IMPALA_HOST` | `coordinator-xxx.dw-xxx.cloudera.site` | CDW Impala VW 호스트 |
| `IMPALA_PORT` | `443` | |
| `IMPALA_HTTP_PATH` | `cliservice` | |
| `IMPALA_DATABASE` | `default` | |
| `GATEWAY_SHARED_SECRET` | `openssl rand -hex 32` 결과 | MCP와 동일 값. **필수** |
| `ENFORCE_SSO_USER_MATCH` | `true` (기본) | CAI 로그인 ID와 LDAP ID가 같아야 로그인 허용 |
| `SESSION_TTL_MINUTES` / `SESSION_IDLE_MINUTES` | `480` / `60` | 토큰 절대/유휴 만료 |
| `MAX_ROWS` | `1000` | 결과 최대 행 수 |
| `IMPALA_CA_CERT` | (선택) | 사설 CA 사용 시 |

> CAI 사용자명과 CDW workload 사용자명이 다르면 `ENFORCE_SSO_USER_MATCH=false`.

### 2-2. Agent Studio에 MCP 등록
**Tools Catalog → MCP Servers → Register**. 둘 중 하나를 선택하세요.

#### Option 1: Git에서 설치 (운영 배포 권장)
```json
{
  "mcpServers": {
    "Impala Per-User": {
      "command": "uvx",
      "args": ["--from", "git+https://<your-git>/impala-per-user-mcp@main", "run-server"],
      "env": {
        "GATEWAY_URL": "",
        "GATEWAY_SHARED_SECRET": ""
      }
    }
  }
}
```

#### Option 2: CAI 프로젝트 로컬 경로에서 실행 (Git 없이)
1. 코드를 Agent Studio 프로젝트 파일시스템에 올립니다.
   - 방법 A: CAI 프로젝트 **Files → Upload**로 `impala-per-user-mcp.zip`을 올린 뒤, Session Terminal에서
     ```bash
     cd /home/cdsw && unzip -o impala-per-user-mcp.zip    # → /home/cdsw/impala-per-user-mcp
     ```
   - 방법 B: Session Terminal에서 `git clone <repo> /home/cdsw/impala-per-user-mcp`
2. 같은 Terminal에서 실행되는지 먼저 확인합니다 (도구 목록이 뜨면 정상, `Ctrl+C`로 종료):
   ```bash
   uvx --from /home/cdsw/impala-per-user-mcp run-server
   # stderr: Starting Impala Per-User MCP Server (transport=stdio)
   ```
3. 등록:
   ```json
   {
     "mcpServers": {
       "Impala Per-User (local)": {
         "command": "uvx",
         "args": ["--from", "/home/cdsw/impala-per-user-mcp", "run-server"],
         "env": {
           "GATEWAY_URL": "",
           "GATEWAY_SHARED_SECRET": ""
         }
       }
     }
   }
   ```

> **주의 1:** Agent Studio는 `command`로 **`uvx`/`npx`만 허용**합니다. iceberg-mcp-server README의
> `"command": "uv", "args": ["--directory", ...]` 형식은 등록 단계에서 거절됩니다. 그래서 `uvx --from <경로>`를 씁니다.
>
> **주의 2:** 코드를 수정하면 다음 실행 때 자동으로 다시 빌드됩니다 (`[tool.uv] cache-keys`에 `src/**/*.py` 포함).
>
> **주의 3 (배포 시):** Studio 안에서 테스트할 때는 프로젝트 `/home/cdsw`가 마운트되어 로컬 경로가 보입니다.
> 하지만 Workbench 2.0.47 이상에서는 **배포된 workflow model**의 root가 배포 디렉터리로 제한되어 `/home/cdsw/impala-per-user-mcp`가
> 보이지 않을 수 있습니다 (Agent Studio 소스 기준, 실환경 미검증). 배포 후 model 로그에 MCP 실행 실패나 경로 없음 오류가 나오면
> Option 1(Git)이나 사내 PyPI(`uvx --index-url <사내 PyPI> --from impala-per-user-mcp run-server`)로 바꾸세요.

#### (참고) Agent Studio 외 MCP 클라이언트: Claude Desktop, CAI Session의 LangGraph 등
`uv`를 직접 쓸 수 있는 클라이언트에서는 원본 README와 같은 형식도 동작합니다:
```json
{
  "mcpServers": {
    "impala-per-user": {
      "command": "uv",
      "args": ["--directory", "/home/cdsw/impala-per-user-mcp", "run", "run-server"],
      "env": {
        "GATEWAY_URL": "https://impala-login.<CAI 도메인>",
        "GATEWAY_SHARED_SECRET": "<secret>",
        "CAI_API_KEY": "<CAI API key, Session이 아니면 필요>"
      }
    }
  }
}
```

#### 공통 env
- `GATEWAY_URL` = `https://impala-login.<CAI 도메인>` (2-1 앱 URL)
- `CAI_API_KEY`는 보통 불필요: workflow pod의 `CDSW_APIV2_KEY`로 CAI 앱 프록시를 통과합니다.
- 사설 CA면 `GATEWAY_CA_BUNDLE=/path/ca.pem` 추가.

### 2-3. Workflow 작성
Agent에 MCP를 붙이고, **Task description에 `{impala_session}` 입력**을 넣습니다 → 배포 앱에 입력칸이 생깁니다.

Task description 예시:
```
사용자 질문: {question}

Impala 도구(list_databases, get_schema, describe_table, execute_query)를 호출할 때
session_token 인자에는 반드시 다음 값을 그대로 넣으세요: {impala_session}
권한 오류(AuthorizationException)가 나면 다른 방법을 시도하지 말고 "해당 데이터에 대한 권한이 없습니다"라고 답하세요.
```
Agent backstory에도 "session_token은 사용자 입력값만 사용, 임의 생성 금지" 한 줄을 넣는 것을 권장합니다.

### 2-4. Workflow 배포
Deploy 시 MCP env에 `GATEWAY_URL`, `GATEWAY_SHARED_SECRET` 실제 값을 입력합니다.

### 2-5. 최종 사용자 흐름
1. `https://impala-login.<CAI 도메인>` 접속 → CAI SSO 사용자명이 자동 입력됨 → LDAP 비밀번호 입력
2. 발급된 `ius_...` 토큰 **복사**
3. 배포된 workflow 앱에서 `impala_session`에 토큰, `question`에 질문 입력 → 실행
4. 쿼리는 **본인 LDAP 계정**으로 실행 → Ranger 정책/감사 로그가 사용자별로 남음
5. 끝나면 게이트웨이에서 **로그아웃**(토큰 즉시 폐기), 아니면 유휴 60분/최대 8시간 후 자동 만료

---

## 보안 설계 요약

| 항목 | 처리 |
|---|---|
| 비밀번호 | 게이트웨이 프로세스 메모리에만 Fernet 암호화 보관. 디스크/LLM/트레이스에 남지 않음 |
| LLM에 보이는 값 | 세션 토큰만 (256-bit random, 서버엔 SHA-256만 저장) |
| 토큰 만료 | 절대 TTL + 유휴 timeout, 로그아웃 시 즉시 폐기, LDAP 인증 실패 시 자동 폐기 |
| API 호출자 제한 | CAI 앱 프록시 인증(API key) + `X-Gateway-Key` shared secret |
| 사용자 바인딩 | CAI `Remote-User`와 LDAP ID 일치 강제 (옵션) |
| 로그인 brute-force | 사용자별 5회 실패 시 5분 잠금 |
| 쿼리 | read-only 1차 필터(단일 statement, SELECT/SHOW/DESCRIBE/WITH/EXPLAIN). **최종 권한은 Ranger** |
| 감사 | 게이트웨이 로그에 `user / sql / rows / 소요시간` 기록 (비밀번호 미기록) |

## 제약 / 참고
- 토큰이 workflow 입력이므로 **Phoenix 트레이스에 토큰 문자열은 남습니다** (비밀번호는 아님). 짧은 TTL + 로그아웃으로 관리하세요.
- 게이트웨이 재시작 시 모든 세션이 사라집니다(의도된 동작) → 사용자 재로그인.
- 게이트웨이를 여러 replica로 띄우면 세션이 공유되지 않습니다. 1개 replica로 운영하세요.
- 쿼리마다 Impala에 새로 접속합니다(LDAP bind 1회/쿼리). 부하가 크면 사용자별 connection 캐시 추가를 고려하세요.
- **대안 (비밀번호 없이)**: Impala `authorized_proxy_user_config`에 서비스 계정을 proxy user로 등록하고 `impala.doas.user=<Remote-User>`로 impersonation 하는 방식도 가능합니다. 이 경우 사용자는 게이트웨이에 SSO로 접속만 하면 되지만, CDW VW 설정 변경이 필요합니다.

## 구조
```
src/impala_user_mcp/
  mcp_server.py   # Agent Studio용 stdio MCP (run-server) — 인증정보 없음
  gateway.py      # CAI Application: 로그인 UI + /api/execute
  sessions.py     # 토큰/세션 저장소, 로그인 rate limit
  backends.py     # ImpalaBackend(impyla, LDAP) / MockBackend(sqlite 데모)
  sql_guard.py    # read-only 검사
cai/launch_gateway.py   # CAI Application 스크립트
scripts/demo_local.py   # 로컬 end-to-end 데모
tests/
```
