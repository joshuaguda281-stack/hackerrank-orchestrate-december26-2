import json

from jsonschema import Draft202012Validator


def obj(**fields):
    return dict(type="object", required=list(fields), properties=fields)


def array(schema):
    return dict(type="array", items=schema)


text = dict(type="string", minLength=1)
number = dict(type="number", minimum=0)
ad = dict(ad_variant_id=text, scope=obj(scope_id=text))
metric = dict(
    name=text,
    value=dict(type=["number", "null"]),
    unit=text,
    status=dict(
        enum=["confirmed", "unavailable", "pending", "partial_window", "projected"]
    ),
)
comparison = dict(arms=array(text), varied=array(text), held_fixed=array(text))
SCHEMA = Draft202012Validator(
    dict(
        type="array",
        minItems=8,
        maxItems=8,
        prefixItems=[
            text,
            array(obj(**ad, allocation_usd=number)),
            number,
            array(
                obj(
                    **ad,
                    primary=obj(**metric),
                    secondary=obj(
                        **metric,
                        operator=dict(enum=["<=", ">="]),
                        limit=number,
                        meets_limit=dict(type=["boolean", "null"]),
                    ),
                )
            ),
            array(
                obj(
                    ad_variant_id=dict(type=["string", "null"]),
                    element=text,
                    proposed_change=text,
                    reference=text,
                )
            ),
            array(
                dict(
                    oneOf=[
                        obj(
                            **comparison,
                            status=dict(const="analyzed"),
                            comparison_id=text,
                            finding=text,
                        ),
                        obj(
                            **comparison,
                            status=dict(const="proposed"),
                            comparison_id=dict(type="null"),
                            decision_rule=text,
                        ),
                    ]
                )
            ),
            array(obj(source_id=text, detail=text)),
            text,
        ],
    )
)


def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def encode(row):
    SCHEMA.validate(row)
    return [compact(v) if isinstance(v, list) else v for v in row]


def decode(row):
    result = [
        json.loads(v) if i in (1, 3, 4, 5, 6) else float(v) if i == 2 else v
        for i, v in enumerate(row)
    ]
    encode(result)
    return result
