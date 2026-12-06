"""Read-only migration checks; database credentials come from libpq service files."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import psycopg2
from psycopg2 import sql


def restore_list(contents):
    """Retain app objects; avoid recreating Supabase's existing public schema."""
    output = []
    skip = re.compile(
        r"^\d+;\s+\d+\s+\d+\s+(?:SCHEMA - public|COMMENT - SCHEMA public|EXTENSION - plpgsql|COMMENT - EXTENSION plpgsql)(?:\s|$)"
    )
    for line in contents.splitlines():
        schema = re.match(r"^\d+;\s+\d+\s+\d+\s+SCHEMA - (\S+)", line)
        if schema and schema.group(1) != "public":
            raise ValueError(
                "O dump contém outro schema. Use um dump restrito a public e revise o conteúdo."
            )
        output.append("; " + line if skip.match(line) else line)
    return "\n".join(output) + "\n"


def snapshot(connection):
    connection.set_session(isolation_level="REPEATABLE READ", readonly=True)
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        cursor.execute("SET LOCAL DateStyle TO 'ISO, YMD'")
        cursor.execute("SELECT current_database(), current_setting('server_version')")
        database, version = cursor.fetchone()
        cursor.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        )
        names = [row[0] for row in cursor.fetchall()]
        tables = {}
        for name in names:
            cursor.execute(
                sql.SQL(
                    "SELECT COUNT(*), md5(COALESCE(string_agg(digest, '' ORDER BY digest), '')) FROM (SELECT md5(row_to_json(t)::text) AS digest FROM {} AS t) AS rows"
                ).format(sql.Identifier("public", name))
            )
            count, digest = cursor.fetchone()
            tables[name] = {"count": count, "digest": digest}
        cursor.execute(
            "SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' ORDER BY sequencename"
        )
        names = [row[0] for row in cursor.fetchall()]
        sequences = {}
        for name in names:
            cursor.execute(
                sql.SQL("SELECT last_value, is_called FROM {}").format(
                    sql.Identifier("public", name)
                )
            )
            value, called = cursor.fetchone()
            sequences[name] = {"last_value": value, "is_called": called}
    return {
        "format": 1,
        "database": database,
        "version": version,
        "tables": tables,
        "sequences": sequences,
    }


def differences(source, target):
    if source.get("format") != 1 or target.get("format") != 1:
        raise ValueError("Formato de manifesto não suportado.")
    result = []
    for kind in ("tables", "sequences"):
        left, right = source[kind], target[kind]
        for name in sorted(set(left) | set(right)):
            if left.get(name) != right.get(name):
                result.append(f"{kind}: public.{name}")
    return result


def private_write(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        os.fchmod(output.fileno(), 0o600)
        output.write(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    toc = commands.add_parser("prepare-toc")
    toc.add_argument("dump")
    toc.add_argument("--out", required=True)
    manifest = commands.add_parser("manifest")
    manifest.add_argument(
        "--service",
        required=True,
        help="Nome em pg_service.conf, sem senha na linha de comando",
    )
    manifest.add_argument("--out", required=True)
    empty = commands.add_parser("check-empty")
    empty.add_argument("--service", required=True)
    compare = commands.add_parser("compare")
    compare.add_argument("source")
    compare.add_argument("target")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare-toc":
            contents = subprocess.run(
                ["pg_restore", "--list", args.dump],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            private_write(args.out, restore_list(contents))
            print("Lista preparada. Nenhuma restauração foi executada.")
        elif args.command == "compare":
            changed = differences(
                json.loads(Path(args.source).read_text()),
                json.loads(Path(args.target).read_text()),
            )
            if changed:
                print("Divergências:\n" + "\n".join(changed))
                return 1
            print(
                "OK: contagens, hashes dos registros e estados das sequências coincidem."
            )
        else:
            with psycopg2.connect(
                service=args.service, connect_timeout=10
            ) as connection:
                if args.command == "manifest":
                    data = snapshot(connection)
                    private_write(
                        args.out, json.dumps(data, indent=2, ensure_ascii=False) + "\n"
                    )
                    print(
                        f"Manifesto gerado: {len(data['tables'])} tabelas, {len(data['sequences'])} sequências."
                    )
                else:
                    connection.set_session(readonly=True)
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','S')) OR EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public')"
                        )
                        if cursor.fetchone()[0]:
                            raise ValueError(
                                "O schema public do destino contém objetos. Revise antes de restaurar; este comando não apaga objetos."
                            )
                    print("Schema public vazio. Nenhuma alteração executada.")
    except psycopg2.Error as exc:
        print(
            f"Falha PostgreSQL ({type(exc).__name__}). Confira conexão, credenciais e permissões do serviço libpq.",
            file=sys.stderr,
        )
        return 1
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        # No connection string or password is accepted as a command-line argument.
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
