from psycopg.types.json import Jsonb

API_ROLES = ["anon", "authenticated", "service_role"]


async def test_rows_are_dicts_and_jsonb_comes_back_as_python_values(pool):
    async with pool.connection() as conn:
        row = await (await conn.execute("select 1 as one, %s::jsonb as doc", (Jsonb({"a": [1, 2]}),))).fetchone()
    assert row == {"one": 1, "doc": {"a": [1, 2]}}


async def test_the_tests_connect_as_the_owner_role_which_is_no_superuser(pool):  # a superuser would skip RLS
    async with pool.connection() as conn:
        query = "select current_user as who, rolsuper from pg_roles where rolname = current_user"
        row = await (await conn.execute(query)).fetchone()
    assert row == {"who": "coach_owner", "rolsuper": False}


async def test_every_coach_table_has_row_level_security_and_no_api_grants(pool):  # §20: server-only database
    async with pool.connection() as conn:
        tables = await (
            await conn.execute(
                "select c.relname, c.relrowsecurity, c.relforcerowsecurity, pg_get_userbyid(c.relowner) as owner"
                " from pg_class c where c.relnamespace = 'coach'::regnamespace and c.relkind = 'r' order by 1"
            )
        ).fetchall()
        granted = await (
            await conn.execute(
                "select distinct c.relname from pg_class c, aclexplode(c.relacl) a"
                " where c.relnamespace = 'coach'::regnamespace and c.relkind in ('r', 'S')"
                " and a.grantee in (select oid from pg_roles where rolname = any(%s::name[])) order by 1",
                (API_ROLES,),
            )
        ).fetchall()
        usage = await (
            await conn.execute(
                "select bool_or(has_schema_privilege(r, 'coach', 'usage')) as usage from unnest(%s::name[]) r",
                (API_ROLES,),
            )
        ).fetchone()
    assert {"learner", "notebook", "engine_call", "event"} <= {t["relname"] for t in tables}
    expected = (True, False, "coach_owner")
    assert [t for t in tables if (t["relrowsecurity"], t["relforcerowsecurity"], t["owner"]) != expected] == []
    assert granted == []  # the template grants new tables and sequences (conftest): every migration revokes them
    assert usage == {"usage": False}
