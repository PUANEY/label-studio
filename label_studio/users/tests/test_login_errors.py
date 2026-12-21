"""Login form distinguishes invalid credentials from disabled accounts (AC-01-01)."""

import pytest
from django.contrib.auth import get_user_model

from users.forms import LoginForm


@pytest.mark.django_db
def test_login_form_emits_stable_error_codes():
    User = get_user_model()
    disabled = User.objects.create_user(email='disabled@example.test', username='disabled', password='secret123')
    disabled.is_active = False
    disabled.save(update_fields=['is_active'])

    disabled_form = LoginForm({'email': 'disabled@example.test', 'password': 'secret123'})
    assert not disabled_form.is_valid()
    assert disabled_form.errors.as_data()['__all__'][0].code == 'account_disabled'

    unknown_form = LoginForm({'email': 'unknown@example.test', 'password': 'secret123'})
    assert not unknown_form.is_valid()
    assert unknown_form.errors.as_data()['__all__'][0].code == 'invalid_credentials'
