[English](README.md) | **한국어**

# DoneProof MCP

[![CI](https://github.com/efficjump/doneproof-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/efficjump/doneproof-mcp/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f.svg)](LICENSE)

구현 목표를 명시적인 인수 조건과 최신 상태를 추적할 수 있는 근거 매트릭스로 바꿉니다. 완료 여부는 모델의 자신감이 아니라 활성 정책, 현재 작업 공간 지문, 해시로 연결된 온전한 원장을 바탕으로 판단합니다.

```mermaid
flowchart LR
    A[구현 목표] --> B[검토 가능한 조건 초안]
    B --> C[활성화된 근거 정책]
    C --> D[검증기 탐색]
    D --> E[승인된 검증]
    E --> F[해시 연결 근거]
    F --> G{최신이며 충분한가?}
    G -->|예| H[완료]
    G -->|아니요| I[실패 또는 불충분]
```

## 주요 특징

- 호스트 모델이 제안한 조건은 명시적으로 활성화하기 전까지 초안으로 유지합니다.
- 필요한 근거 종류와 최소 통과 횟수를 정책으로 정의합니다.
- 현재 프로젝트 매니페스트에서 실행 가능한 검증기를 동적으로 찾습니다.
- 직접 argv 명령을 실행할 때 일회용 승인 토큰을 사용합니다.
- 작업 공간 지문으로 오래된 근거를 명확히 구분합니다.
- 직접 관찰한 근거와 사람이 확인한 진술을 각각 `observed`, `attested`로 기록합니다.
- SHA-256 해시 체인으로 추가 전용 근거 원장을 만들고 변조를 탐지합니다.
- 완료 판단과 Markdown 증명 보고서를 결정론적으로 생성합니다.

## 설치

```bash
uv tool install "git+https://github.com/efficjump/doneproof-mcp.git"
doneproof-mcp --transport stdio
```

소스에서 개발하려면 다음 명령을 사용합니다.

```bash
git clone https://github.com/efficjump/doneproof-mcp.git
cd doneproof-mcp
uv sync --all-extras --locked
uv run doneproof-mcp --transport stdio
```

## 일반 MCP 클라이언트 설정

```json
{
  "mcpServers": {
    "doneproof": {
      "command": "doneproof-mcp",
      "args": ["--transport", "stdio"]
    }
  }
}
```

도구로 설치한 뒤에는 로컬 체크아웃 경로가 필요하지 않습니다.

## 도구 흐름

| 단계 | 도구 |
| --- | --- |
| 작업 상태 | `create_task`, `list_tasks`, `get_task` |
| 조건 | `derive_criteria`, `set_criteria` |
| 검증 | `discover_verifiers`, `prepare_verification`, `execute_verification` |
| 근거 | `record_file_evidence`, `record_attestation` |
| 판정 | `assess_completion`, `build_proof_report` |

`record_file_evidence`는 예상 SHA-256이 없으면 `unknown`을 반환합니다. 파일이 존재한다는 사실만으로 의미적 정확성을 증명하지 않으며, 수동 검토는 진술 근거로 명확히 표시합니다.

## 안전 모델

- 프로젝트 루트는 `DONEPROOF_ALLOWED_ROOTS`로 제한합니다.
- 검증 명령은 현재 프로젝트에서 발견한 명령이어야 합니다.
- 명령은 argv 실행, 출력 제한, 시간 제한, 일회용 계획 토큰을 사용합니다.
- 작업 공간을 쓰는 명령은 별도 승인이 필요합니다.
- 사용자 텍스트와 명령 출력은 저장 전에 민감 정보를 가립니다.
- 근거 원장이 유효하지 않거나 변조되면 추가 기록을 거부합니다.

이 서버는 운영체제 수준의 샌드박스가 아닙니다. 신뢰할 수 없는 프로젝트에는 격리된 환경을 사용하세요.

## Streamable HTTP

```bash
doneproof-mcp --transport streamable-http --host 127.0.0.1 --port 8767
```

기본 엔드포인트는 `http://127.0.0.1:8767/mcp`입니다.

## 개발

```bash
uv sync --all-extras --locked
uv run ruff format --check .
uv run ruff check .
uv run mypy src
uv run pytest --cov --cov-report=term-missing
uv build
```

자세한 내용은 [아키텍처](docs/architecture.md), [보안 정책](SECURITY.md), [기여 안내](CONTRIBUTING.md)를 참고하세요.

## 라이선스

[MIT](LICENSE)
