# Litmus 🧪

**Agentic DataOps & AIOps Framework for Snowflake**

Litmus is a production-grade framework that automates Data Quality and Drift Detection using an Agentic workflow.

## Core Principles
- **Snowflake Native**: Configs and Reports live in Snowflake.
- **Agentic Setup**: Chat with the agent to configure tests.
- **GitOps Execution**: CLI-driven execution for CI/CD.

## Stack
- **Engine**: Great Expectations & Evidently
- **LLM**: AWS Bedrock (Real or LocalStack)
- **Infra**: LocalStack (Dev) / AWS (Prod)

## Quick Start (LocalStack)
1. **Start Emulator**:
   ```bash
   docker-compose up -d
   ./init-localstack.sh
   # Ensure env has AWS_ENDPOINT_URL=http://localhost:4566
   ```

2. **Run Agent**:
   ```bash
   make agent
   ```
