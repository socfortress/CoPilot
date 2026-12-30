"""The Jinja2 sandbox for templates people write: notification messages, emails, case reports.

Such a template is untrusted input: an analyst can save one. ``SandboxedEnvironment`` keeps it from every
name that starts with an underscore, but it may call any other method of any object it is given, and two of
those lead out of the sandbox:

- ``parse_raw``, which every Pydantic model still has, loads a pickle when it is asked to, and loading a
  pickle runs code.
- ``str.format`` is guarded on a text (``"{0}".format(x)``), not when it is taken from the class ``str``.
  From there it reads underscored names too, as far as the backend's environment and the secrets in it.

So a template gets plain data (``plain_data``), never an object with methods of its own. ``TemplateSandbox``
is for what gets in all the same: it reads a model's fields and nothing else, and nothing at all of a class.
"""

from __future__ import annotations

from typing import Any
from typing import Mapping

from jinja2.sandbox import SandboxedEnvironment
from pydantic import BaseModel


class TemplateSandbox(SandboxedEnvironment):
    """``SandboxedEnvironment`` without the two ways out of it that the module's docstring names."""

    def is_safe_attribute(self, obj: Any, attr: str, value: Any) -> bool:
        if isinstance(obj, type):
            return False
        if isinstance(obj, BaseModel):
            return attr in type(obj).model_fields
        return super().is_safe_attribute(obj, attr, value)


def plain_data(value: Any) -> Any:
    """A copy of ``value`` for a template to read: a model as the dict of its fields, at any depth.

    What isn't a model or a collection stays as it is, so ``{{ event.severity.value }}`` and
    ``{{ created_at.strftime('%d.%m.%Y') }}`` work as before.
    """
    if isinstance(value, BaseModel):
        value = {name: getattr(value, name) for name in type(value).model_fields}
    if isinstance(value, Mapping):
        return {key: plain_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [plain_data(item) for item in value]
    return value
