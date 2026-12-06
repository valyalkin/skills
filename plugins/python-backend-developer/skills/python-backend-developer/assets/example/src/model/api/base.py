"""The base every wire model extends."""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    """camelCase on the wire, snake_case in Python, immutable everywhere.

    - `alias_generator=to_camel` gives the same JSON as the Kotlin service, so one frontend and
      one generated client work against either. Validation errors report the alias (`amountCents`),
      which is the name the caller actually sent.
    - `extra="ignore"` - **unknown properties are accepted, not rejected.** A caller that sends a
      field this version does not know was deployed first; rejecting it would mean the two can only
      be released in one order. A test pins this.
    - `frozen=True` - a request or response is a value, not something to mutate on its way through.
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="ignore",
        frozen=True,
    )
