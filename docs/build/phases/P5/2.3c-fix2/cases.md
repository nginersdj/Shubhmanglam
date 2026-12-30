# Task 2.3c-fix2 Test Cases

| Case | Level | Description | Expected |
| :--- | :--- | :--- | :--- |
| `voice-speech#fix2` | contract | `test_2_3c_17_dockerfile_compose_and_health_contract` verifies `docker-compose.yml` `voice-speech.healthcheck` targets `/readyz` (matching `5.1-fix1`). | Passes (`assert "/readyz" in str(healthcheck)`), and `/healthz` (200) and `/readyz` (200/503) runtime assertions remain intact. |
