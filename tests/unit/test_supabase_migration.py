from copy import deepcopy

import pytest

from scripts.supabase_migration import differences, restore_list


def test_restore_list_skips_only_existing_schema_and_builtin_extension():
    toc = """; archive header
5; 2615 2200 SCHEMA - public old_owner
6; 0 0 COMMENT - SCHEMA public old_owner
7; 3079 123 EXTENSION - plpgsql old_owner
8; 0 0 COMMENT - EXTENSION plpgsql old_owner
9; 1259 456 TABLE public scopes old_owner
10; 0 456 TABLE DATA public scopes old_owner
11; 1259 789 SEQUENCE public numbering old_owner
12; 0 0 SEQUENCE SET public numbering old_owner
13; 1255 333 FUNCTION public public_function() old_owner
"""
    result = restore_list(toc)
    active = [line for line in result.splitlines() if not line.startswith(";")]
    assert len(active) == 5
    assert any("TABLE DATA public scopes" in line for line in active)
    assert any("SEQUENCE SET" in line for line in active)
    assert any("FUNCTION" in line for line in active)
    assert "; 5;" in result and "; 8;" in result


def test_restore_list_rejects_dump_with_an_unexpected_schema():
    with pytest.raises(ValueError, match="outro schema"):
        restore_list("1; 2615 123 SCHEMA - auth owner\n")


def test_manifest_comparison_detects_changes_even_with_equal_record_counts():
    source = {
        "format": 1,
        "database": "appdb",
        "version": "15.20",
        "tables": {"scopes": {"count": 2, "digest": "original"}},
        "sequences": {"numbering": {"last_value": 42, "is_called": True}},
    }
    target = deepcopy(source)
    target.update(database="postgres", version="17")
    assert differences(source, target) == []
    target["tables"]["scopes"]["digest"] = "modified"
    assert differences(source, target) == ["tables: public.scopes"]
    target = deepcopy(source)
    target["sequences"]["numbering"]["is_called"] = False
    assert differences(source, target) == ["sequences: public.numbering"]
    target = deepcopy(source)
    del target["tables"]["scopes"]
    assert differences(source, target) == ["tables: public.scopes"]
