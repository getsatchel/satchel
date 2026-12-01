"""Query fingerprints (satchel.curation.fingerprint): pure, no database."""

from __future__ import annotations

import pytest

from satchel.curation.fingerprint import (
    Fingerprint,
    Param,
    fingerprint_metric_query,
    fingerprint_sql,
    placeholders,
    pretty,
)

DIALECTS = ["duckdb", "postgres", "bigquery", "snowflake"]

REVENUE = """
select region, sum(amount) as revenue
from orders
where order_date >= '{start}' and order_date < '{end}'
group by region
"""


def fp(sql: str, dialect: str | None = "duckdb") -> Fingerprint:
    result = fingerprint_sql(sql, dialect)
    assert result is not None
    return result


def test_key_shape() -> None:
    result = fp("select a from t where b = 1")
    assert result.key.startswith("sql:")
    assert len(result.key) == len("sql:") + 16
    assert "\n" not in result.canonical


def test_whitespace_case_semicolon_and_comment_invariance() -> None:
    a = fp("select region, sum(amount) from orders where status = 'paid' group by region")
    b = fp(
        "SELECT  Region,\n  SUM(Amount)\nFROM Orders -- paid only\n"
        "WHERE STATUS = 'refunded'\nGROUP BY REGION;"
    )
    assert a.key == b.key
    assert a.canonical == b.canonical
    assert "--" not in b.canonical and "/*" not in b.canonical


def test_same_shape_different_dates_share_key_with_start_end_params() -> None:
    march = fp(REVENUE.format(start="2026-03-01", end="2026-04-01"))
    q3 = fp(REVENUE.format(start="2026-07-01", end="2026-10-01"))
    assert march.key == q3.key
    assert march.params == (
        Param("start", "date", "2026-03-01"),
        Param("end", "date", "2026-04-01"),
    )
    assert [p.value for p in q3.params] == ["2026-07-01", "2026-10-01"]
    assert ":start" in march.canonical and ":end" in march.canonical
    assert "2026" not in march.canonical


def test_in_list_is_one_list_param() -> None:
    result = fp("select * from orders where status in ('a', 'b')")
    assert result.params == (Param("status", "text", ["a", "b"], list=True),)
    assert "IN (:status)" in result.canonical
    other = fp("select * from orders where status in ('c')")
    assert other.key == result.key


def test_in_list_mixed_types_is_text() -> None:
    (param,) = fp("select * from t where x in (1, 'a')").params
    assert param.type == "text" and param.value == [1, "a"] and param.list


def test_between_names_start_end() -> None:
    result = fp("select * from t where d between '2026-01-01' and '2026-01-31'")
    assert result.params == (
        Param("start", "date", "2026-01-01"),
        Param("end", "date", "2026-01-31"),
    )
    assert "BETWEEN :start AND :end" in result.canonical


def test_typed_date_and_timestamp_literals() -> None:
    a = fp("select * from t where d >= DATE '2026-03-01' and ts < TIMESTAMP '2026-04-01 00:00:00'")
    assert [(p.name, p.type, p.value) for p in a.params] == [
        ("d", "date", "2026-03-01"),
        ("ts", "timestamp", "2026-04-01 00:00:00"),
    ]
    b = fp("select * from t where d = cast('2026-03-01' as date)")
    assert b.params == (Param("d", "date", "2026-03-01"),)
    assert "CAST" not in b.canonical


def test_timestamp_string_literal() -> None:
    (param,) = fp("select * from t where ts > '2026-03-01T10:00:00Z'").params
    assert param.type == "timestamp"


def test_limit_and_select_literals_stay_in_shape() -> None:
    a = fp("select 'x' as tag, a from t where b = 1 limit 10")
    assert "LIMIT 10" in a.canonical and "'x'" in a.canonical
    assert [p.name for p in a.params] == ["b"]
    assert fp("select 'x' as tag, a from t where b = 2 limit 20").key != a.key
    assert fp("select 'y' as tag, a from t where b = 1 limit 10").key != a.key


def test_case_branches_and_function_args_stay() -> None:
    result = fp(
        "select case when status = 'paid' then 1 else 0 end from t "
        "where date_trunc('month', d) = '2026-03-01'"
    )
    assert [p.name for p in result.params] == ["d"]
    assert "'paid'" in result.canonical and "'month'" in result.canonical.lower()


def test_different_shapes_get_different_keys() -> None:
    base = fp("select a from t where b = 1")
    assert fp("select a from t where b = 1 and c = 2").key != base.key
    assert fp("select a from t where b > 1").key != base.key
    assert fp("select a from u where b = 1").key != base.key
    assert fp("select c from t where b = 1").key != base.key
    assert fp("select a, count(*) from t where b = 1 group by a").key != base.key


def test_number_and_boolean_params() -> None:
    result = fp("select * from t where qty > 5 and price <= 9.5 and active = true and x = -3")
    assert result.params == (
        Param("qty", "number", 5),
        Param("price", "number", 9.5),
        Param("active", "boolean", True),
        Param("x", "number", -3),
    )


def test_literal_on_left_flips_bound() -> None:
    result = fp("select * from t where '2026-01-01' <= d and d < '2026-02-01'")
    assert [p.name for p in result.params] == ["start", "end"]


def test_filters_in_cte_subquery_having_and_join() -> None:
    result = fp(
        "with recent as (select * from orders where created > '2026-01-01') "
        "select r.region, count(*) from recent r "
        "join customers c on c.id = r.customer_id and c.tier = 'gold' "
        "where r.id in (select order_id from refunds where reason = 'damaged') "
        "group by r.region having sum(r.amount) > 10"
    )
    assert [(p.name, p.value) for p in result.params] == [
        ("created", "2026-01-01"),
        ("tier", "gold"),
        ("reason", "damaged"),
        ("amount", 10),
    ]


def test_name_collisions_and_multiple_ranges() -> None:
    result = fp(
        "select * from t where (a = 1 or a = 2) "
        "and d >= '2026-01-01' and d < '2026-02-01' "
        "and s.e >= 1 and e <= 9"
    )
    assert [p.name for p in result.params] == ["a", "a_2", "start", "end", "e_start", "e_end"]


def test_one_sided_bound_uses_column_name() -> None:
    result = fp("select * from t where d >= '2026-01-01' and d >= '2026-02-01'")
    assert [p.name for p in result.params] == ["d", "d_2"]


def test_names_are_sanitized() -> None:
    (param,) = fp('select * from t where "Order Date" = \'2026-01-01\'').params
    assert param.name == "order_date"


@pytest.mark.parametrize("dialect", DIALECTS)
def test_each_dialect_renders_colon_placeholders(dialect: str) -> None:
    result = fp(
        "select a from t where b = 'x' and c in ('p', 'q') and d between 1 and 2", dialect
    )
    assert ":b" in result.canonical and "IN (:c)" in result.canonical
    assert ":start" in result.canonical and ":end" in result.canonical
    for foreign in ("$b", "@b", "%(b)s"):
        assert foreign not in result.canonical
    assert placeholders(result.canonical, dialect) == ["b", "c", "start", "end"]


def test_postgres_cast_is_not_a_placeholder() -> None:
    result = fp("select a::int from t where d::date = '2026-01-01'", "postgres")
    assert result.params == (Param("d", "date", "2026-01-01"),)
    assert placeholders(result.canonical, "postgres") == ["d"]
    assert placeholders("select x::int, y::date from t where z = :z", "postgres") == ["z"]


@pytest.mark.parametrize(
    "sql",
    ["delete from x", "selec x frm", "", "select 1; select 2", "insert into t values (1)"],
)
def test_unparseable_or_not_a_query_is_none(sql: str) -> None:
    assert fingerprint_sql(sql, "duckdb") is None


def test_union_is_a_query() -> None:
    result = fp("select a from t where b = 1 union all select a from u where b = 2")
    assert [p.name for p in result.params] == ["b", "b_2"]


def test_placeholders_round_trip() -> None:
    result = fp(REVENUE.format(start="2026-03-01", end="2026-04-01") + " having sum(amount) > 5")
    assert placeholders(result.canonical, "duckdb") == [p.name for p in result.params]


def test_placeholders_raises_on_bad_sql() -> None:
    with pytest.raises(ValueError):
        placeholders("selec x frm")


def test_placeholders_distinct_in_order() -> None:
    assert placeholders("select * from t where a = :x and b = :y and c = :x") == ["x", "y"]


def test_metric_query_ignores_filters_and_sorts_metrics() -> None:
    a = fingerprint_metric_query({
        "metrics": ["revenue", "orders"],
        "dimensions": ["region"],
        "filters": ["{{ TimeDimension('metric_time') }} >= '2026-03-01'"],
        "limit": 10,
    })
    b = fingerprint_metric_query({
        "metrics": ["orders", "revenue"],
        "dimensions": ["region"],
        "filters": ["{{ TimeDimension('metric_time') }} >= '2026-07-01'"],
        "limit": 10,
    })
    assert a.key == b.key and a.key.startswith("metric:")
    assert a.params == ()
    assert fingerprint_metric_query({"metrics": ["orders"], "limit": 10}).key != a.key
    assert fingerprint_metric_query({**a.__dict__, "metrics": ["revenue"]}).key != a.key


def test_metric_query_accepts_dicts_and_missing_keys() -> None:
    result = fingerprint_metric_query({"metrics": [{"name": "b"}, {"name": "a"}]})
    assert result.canonical.index('"a"') < result.canonical.index('"b"')
    assert fingerprint_metric_query({}).key.startswith("metric:")


def test_pretty_is_multiline_with_placeholders() -> None:
    result = fp(REVENUE.format(start="2026-03-01", end="2026-04-01"))
    for dialect in DIALECTS:
        text = pretty(fp(REVENUE.format(start="a", end="b"), dialect).canonical, dialect)
        assert "\n" in text and ":start" in text and ":end" in text
    text = pretty(result.canonical, "duckdb")
    assert "\n" in text
    assert ":start" in text and ":end" in text
    assert placeholders(text, "duckdb") == ["start", "end"]
