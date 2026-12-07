import json
import os
from pathlib import Path
import subprocess
import textwrap

import pytest


def deploy(tmp_path, settings=None):
    workflow = Path(".github/workflows/deploy-api.yml").read_text()
    script = textwrap.dedent(
        workflow.split("      - name: Deploy to Cloud Run", 1)[1].split(
            "        run: |\n", 1
        )[1]
    )
    replacements = {
        "${{ env.SERVICE_NAME }}": "ta-api",
        "${{ secrets.GCP_PROJECT_ID }}": "test-project",
        "${{ github.sha }}": "test-commit",
        "${{ env.REGION }}": "test-region",
        "${{ env.ENV_VARS }}": "JWT_ACCESS_EXPIRES_SECONDS=3600",
    }
    for key, value in replacements.items():
        script = script.replace(key, value)
    executable = tmp_path / "gcloud"
    executable.write_text(
        "#!/usr/bin/env python3\nimport json,os,sys\nwith open(os.environ['CAPTURE_PATH'],'w') as out: json.dump(sys.argv[1:],out)\n"
    )
    executable.chmod(0o700)
    capture = tmp_path / "args.json"
    env = {
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "CAPTURE_PATH": str(capture),
        "SECRETS": "DB_PASSWORD=DB_PASSWORD:latest,SECRET_KEY=SECRET_KEY:latest",
        **(settings or {}),
    }
    result = subprocess.run(
        ["bash"], input=script, text=True, capture_output=True, env=env
    )
    args = json.loads(capture.read_text()) if capture.exists() else None
    return result, args


def argument(args, name):
    return args[args.index(name) + 1]


def test_default_deploy_preserves_existing_database_environment(tmp_path):
    result, args = deploy(tmp_path)
    assert result.returncode == 0, result.stderr
    updates = argument(args, "--update-env-vars")
    assert "DB_HOST=" not in updates and "DB_NAME=" not in updates
    assert "DATABASE_URL" not in argument(args, "--update-secrets")
    assert "--clear-env-vars" not in args and "--clear-secrets" not in args
    assert "--network=app-vpc" in args and "--subnet=run-subnet" in args


def test_supabase_deploy_uses_a_secret_reference_and_transaction_mode(tmp_path):
    result, args = deploy(
        tmp_path,
        {
            "DATABASE_URL_SECRET": "TRIAGEM_DATABASE_URL:7",
            "DB_POOL_MODE": "transaction",
            "DB_SSLMODE": "require",
            "DB_HOST": "pooler.example.invalid",
            "DB_PORT": "6543",
        },
    )
    assert result.returncode == 0, result.stderr
    assert "DATABASE_URL=TRIAGEM_DATABASE_URL:7" in argument(args, "--update-secrets")
    updates = argument(args, "--update-env-vars")
    assert "DB_POOL_MODE=transaction" in updates and "DB_SSLMODE=require" in updates
    assert "DB_HOST=pooler.example.invalid" in updates and "DB_PORT=6543" in updates
    assert "10.10.1.2" not in updates


@pytest.mark.parametrize(
    "settings",
    [
        {"DATABASE_URL_SECRET": "postgresql://password-do-not-print@host/db"},
        {"DB_HOST": "host,OTHER=unexpected"},
    ],
)
def test_invalid_deploy_inputs_stop_without_leaking_values_or_calling_gcloud(
    tmp_path, settings
):
    result, args = deploy(tmp_path, settings)
    assert result.returncode != 0 and args is None
    assert "password-do-not-print" not in result.stderr + result.stdout
