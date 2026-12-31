from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=180, pattern=r'^[^"\\#\p{C}\p{Zl}\p{Zp}]+$'
    ),
]


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", validate_default=True)
