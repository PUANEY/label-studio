"""Regression tests for canonical result type casing stored from model output."""

from types import SimpleNamespace

from mzs.prelabel.schema import compile_schema
from mzs.prelabel.validation import OK, validate

CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<Choices name="label" toName="image">'
    '<Choice value="猫"/><Choice value="椅子"/><Choice value="树"/>'
    '</Choices></View>'
)


def test_validate_normalizes_result_type_to_label_studio_canonical_case():
    schema = compile_schema(SimpleNamespace(label_config=CONFIG))
    payload = {
        'request_id': 'r-type-case',
        'model_version': 'glm-5.3-flash',
        'items': [
            {
                'task_id': 48,
                'status': 'ok',
                'score': 0.98,
                'result': [
                    {
                        'id': 'pred-48',
                        'from_name': 'label',
                        'to_name': 'image',
                        'type': 'Choices',
                        'value': {'choices': ['猫']},
                        'score': 0.98,
                    }
                ],
            }
        ],
    }

    outcomes = validate(
        payload,
        request_id='r-type-case',
        task_ids=[48],
        label_config=CONFIG,
        controls=schema.controls,
        model_version='glm-5.3-flash',
        min_score=0.35,
    )

    outcome = outcomes[48]
    assert outcome.state == OK
    assert outcome.result[0]['type'] == 'choices'
    assert outcome.result[0]['value'] == {'choices': ['猫']}
