# Impala Per-User MCP for Cloudera AI Agent Studio

Agent Studio 워크플로에서 질문한 사람을 **CAI 로그인(SSO)으로 자동 확인**하고, 그 사용자의 Ranger 권한으로 Impala를 조회합니다.
사용자는 비밀번호나 토큰을 입력하지 않습니다.

## 동작 구조

```
사용자 (CAI SSO 로그인 상태)
  │ 질문
  ▼
워크플로 앱 + SSO 프록시 (cai/run_app_sso.py)
  │ ① Remote-User 헤더로 사용자 확인
  │ ② 게이트웨이에서 임시 토큰 발급 (/api/issue)
  │ ③ 토큰을 대화 context에 자동 첨부
  ▼
Agent Studio 워크플로 모델 ── MCP (run-server)
                              │ ④ 토큰 + SQL
                              ▼
게이트웨이 앱 impala-login (impala_user_mcp.gateway)
  │ ⑤ 서비스 계정으로 접속, impala.doas.user = 질문한 사용자
  ▼
Impala (CDW) ── Ranger 권한은 질문한 사용자 기준
```

Agent Studio는 접속한 사용자를 MCP에 전달하지 않습니다. 그래서 배포된 워크플로 앱 앞에 작은 프록시를 두어 사용자를 확인합니다.
Agent Studio의 Test 화면은 이 프록시를 거치지 않으므로 **배포된 앱에서만** 동작합니다.

## 파일

| 파일 | 역할 |
|---|---|
| `src/impala_user_mcp/mcp_server.py` | Agent Studio가 실행하는 MCP. 인증정보 없이 토큰과 SQL만 전달 |
| `src/impala_user_mcp/gateway.py` | 게이트웨이 API. 토큰 발급, 토큰 → 사용자 확인, 쿼리 실행 |
| `src/impala_user_mcp/sessions.py` | 토큰 저장소 (메모리, 만료 처리) |
| `src/impala_user_mcp/backends.py` | Impala 접속과 위임(doAs) 실행 |
| `src/impala_user_mcp/sql_guard.py` | 읽기 전용 SQL 검사 |
| `cai/launch_gateway.py` | 게이트웨이 앱 시작 스크립트 |
| `cai/launch_workflow_sso.py` | 워크플로 앱 시작 스크립트 (프록시 포함) |
| `cai/run_app_sso.py` | SSO 프록시 본체 |

MCP 도구: `whoami`, `list_databases`, `get_schema`, `describe_table`, `execute_query` (모두 읽기 전용)

## 준비물

- Agent Studio가 설치된 CAI 프로젝트 (Agent Studio 3.0.0에서 확인)
- Impala Virtual Warehouse와 그 설정을 볼 수 있는 권한
- 위임이 허용된 LDAP 서비스 계정
- CAI API 키 (애플리케이션 접속 권한 포함)
- `openssl rand -hex 32`로 만든 **서로 다른** 비밀값 2개: `GATEWAY_SHARED_SECRET`, `SSO_ISSUER_SECRET`

비밀값은 Git, 채팅, 문서에 적지 말고 각 앱의 환경변수에만 넣으세요.

## 설치

### 1. Impala 위임 확인

CDW → Impala Virtual Warehouse → **Configurations → Impala Coordinator → `flagfile`** 에서 확인합니다.

```
authorized_proxy_user_config=<서비스계정>=<사용자1>,<사용자2>
```

값을 바꾸면 Virtual Warehouse가 재시작될 수 있습니다. 여러 계정은 `;`로 구분합니다.

### 2. 코드 받기

Agent Studio와 **같은 프로젝트**의 터미널에서 실행합니다.

```bash
git clone https://github.com/violetamineral/cloudera-impala-mcp.git /home/cdsw/mcp
```

다른 경로에 받으면 두 앱에 환경변수 `MCP_HOME`을 추가하세요.

### 3. 게이트웨이 앱 만들기

CAI → Applications → New Application

| 항목 | 값 |
|---|---|
| Name / Subdomain | `impala-login` |
| Script | `mcp/cai/launch_gateway.py` |
| Runtime | PBJ Workbench, Python 3.10 이상, 1 vCPU / 2 GB |
| Allow Unauthenticated Access | **끄기** |

| 환경변수 | 값 |
|---|---|
| `IMPALA_HOST` | Virtual Warehouse의 coordinator 호스트 |
| `IMPALA_PORT` | `443` |
| `IMPALA_HTTP_PATH` | `cliservice` |
| `IMPALA_DATABASE` | 기본 데이터베이스 |
| `IMPALA_SERVICE_USER` | 1번에서 확인한 서비스 계정 |
| `IMPALA_SERVICE_PASSWORD` | 서비스 계정의 LDAP 비밀번호 |
| `GATEWAY_SHARED_SECRET` | 비밀값 1 (MCP와 같은 값) |
| `SSO_ISSUER_SECRET` | 비밀값 2 (워크플로 앱과 같은 값) |

선택: `SSO_TOKEN_MINUTES`(기본 30), `MAX_ROWS`(기본 1000), `IMPALA_CA_CERT`

### 4. MCP 등록

Agent Studio → Tools Catalog → MCP Servers → Register. 이름에는 괄호를 쓸 수 없습니다.

```json
{
  "mcpServers": {
    "Impala Per-User SSO": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/violetamineral/cloudera-impala-mcp.git@main", "run-server"],
      "env": {
        "GATEWAY_URL": "dummy",
        "GATEWAY_SHARED_SECRET": "dummy",
        "CAI_API_KEY": "dummy"
      }
    }
  }
}
```

MCP는 격리된 환경에서 실행되어 로컬 경로(`/home/cdsw/...`)와 프로젝트의 API 키를 볼 수 없습니다.
그래서 Git 주소로 등록하고 `CAI_API_KEY`를 따로 넣습니다.

### 5. 워크플로 만들기

1. **Conversational 켜기, Manager Agent 끄기**
2. 에이전트를 만들고 4번의 MCP를 연결합니다. Backstory에 아래 내용을 넣습니다.
   ```
   Impala 도구의 session_token에는 대화 맥락(context)에 들어 있는 ius_로 시작하는 값만 그대로 사용한다.
   토큰을 지어내지 않고, 답변에 표시하지 않는다. 토큰이 없거나 오류가 나면 재시도하지 않고 오류 내용을 그대로 알린다.
   ```
3. Add Tasks에서 대화 Task의 담당 에이전트를 지정합니다.
4. Configure에서 실제 값을 넣습니다: `GATEWAY_URL`(`https://impala-login.<CAI 도메인>`), `GATEWAY_SHARED_SECRET`, `CAI_API_KEY`
5. Deploy

### 6. 워크플로 앱에 SSO 프록시 연결

CAI → Applications → `Workflow: <워크플로 이름>` → Settings

- **Script**: `mcp/cai/launch_workflow_sso.py`
- **Allow Unauthenticated Access**: 끄기
- 기존 환경변수는 그대로 두고 아래를 추가합니다.

| 환경변수 | 값 |
|---|---|
| `GATEWAY_URL` | `https://impala-login.<CAI 도메인>` |
| `GATEWAY_CA_BUNDLE` | `/etc/ssl/certs/ca-certificates.crt` |
| `SSO_ISSUER_SECRET` | 비밀값 2 |

> **워크플로를 재배포하면 이 앱이 새로 만들어져 6번 설정이 초기화됩니다.** 재배포할 때마다 6번을 다시 하세요.

## 확인

배포된 워크플로 앱에서 `지금 접속한 사용자와 데이터베이스 목록을 알려줘`라고 질문합니다.
서로 다른 계정으로 질문해 사용자 이름과 보이는 데이터가 달라지면 정상입니다.

게이트웨이 앱의 Container Logs에는 다음과 같이 남습니다.

```
sso token issued user=<사용자>
query ok user=<사용자> rows=... sql=...
```

## 문제 해결

| 증상 | 원인과 해결 |
|---|---|
| `gateway returned HTTP 302` | MCP에 `CAI_API_KEY`가 없거나 잘못됨 |
| `Request URL is missing an 'http://'` | `GATEWAY_URL`에 `https://`가 없거나 `dummy`가 그대로 남음 |
| `Distribution not found at: file:///home/cdsw/...` | MCP를 로컬 경로로 등록함. Git 주소로 등록 |
| 에이전트가 토큰이 없다고 답함 | Test 화면에서 실행했거나, 재배포로 6번 설정이 초기화됨 |
| `사용자 토큰 발급 실패: gateway HTTP 401 / 503` | 두 앱의 `SSO_ISSUER_SECRET`이 다르거나, 없거나, `GATEWAY_SHARED_SECRET`과 같음 |
| `IMPALA_SERVICE_USER / ... are not set` | 게이트웨이 앱에 서비스 계정 변수가 없음 |
| `Impala rejected the gateway service account` | 서비스 계정의 LDAP ID 또는 비밀번호 오류 |
| `Impala delegation is not active` | `authorized_proxy_user_config`에 서비스 계정이나 사용자가 없음 |
| `AuthorizationException` | 연결은 정상. 해당 사용자의 Ranger 권한 부족 |

## 보안

- 토큰은 기본 30분 뒤 만료되고, 게이트웨이를 재시작하면 모두 무효가 됩니다. 게이트웨이는 1개만 실행하세요.
- 토큰은 워크플로 실행 기록에 남습니다. 토큰만으로는 조회할 수 없고 `GATEWAY_SHARED_SECRET`과 CAI API 키도 필요합니다.
- 사용자 지정 토큰은 `SSO_ISSUER_SECRET`을 가진 워크플로 앱만 발급받을 수 있습니다. MCP의 비밀값으로는 발급되지 않습니다.
- 게이트웨이는 조회 전에 `effective_user()`를 확인하고, 위임이 적용되지 않았으면 중단합니다.
- 운영에서는 `admin` 대신 전용 서비스 계정을 쓰고, 위임 대상을 `*`가 아닌 실제 사용자로 제한하세요.
- 게이트웨이 첫 화면의 LDAP 로그인은 연결 점검용입니다. 일반 사용자는 쓸 필요가 없습니다.
