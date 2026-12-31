"""The strict form of a tool's manifest.json, and the checks that follow from it.

A manifest is a request. What it may ask for is fixed here, and it cannot approve itself.
"""

import json
import math
import unicodedata
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from app.tools.contract import Observation, ToolOutput

# Fixed ceilings. No manifest can go above them.
MAX_SECONDS = 120
MAX_MEMORY_MB = 2048
MAX_OBSERVATIONS = 100
MAX_TEXT = 500  # characters of each text copied from a file
MAX_MANIFEST_BYTES = 32 * 1024

# Closed lists. A new entry is a code change with its own review.
Category = Literal["metadata", "structure", "local_editing", "video_continuity"]
EvidenceType = Literal[
    "metadata_facts", "file_structure", "thumbnail_mismatch", "copied_region", "temporal_discontinuity",
    "frame_measurement",
]
MediaType = Literal["image/jpeg", "image/png", "image/webp", "video/mp4"]
Licence = Literal["MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC"]


class ManifestError(ValueError):
    """The message is ours and safe to show."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


def _one_plain_line(text: str) -> str:
    if text != text.strip() or not text.isprintable():
        raise ValueError("must be one line of printable text")
    return text


Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
# The model will read these texts, so they are short and hold no hidden characters.
Line = Annotated[str, Field(min_length=1, max_length=200)]


# ── Arguments. There is no type for free text or a path: code supplies the file ──


class _Bounds(_Strict):
    minimum: float
    maximum: float

    @model_validator(mode="after")
    def _in_order(self):
        if self.minimum > self.maximum:
            raise ValueError("minimum is above maximum")
        return self

    def _in_range(self, value: Any) -> bool:
        return type(value) in (int, float) and self.minimum <= value <= self.maximum


class NumberArgument(_Bounds):
    type: Literal["number"]
    description: Line
    required: bool

    def accepts(self, value: Any) -> bool:
        return self._in_range(value)


class IntegerArgument(_Bounds):
    type: Literal["integer"]
    description: Line
    required: bool

    def accepts(self, value: Any) -> bool:
        return type(value) is int and self._in_range(value)


class BooleanArgument(_Strict):
    type: Literal["boolean"]
    description: Line
    required: bool

    def accepts(self, value: Any) -> bool:
        return type(value) is bool


class ChoiceArgument(_Strict):
    type: Literal["choice"]
    description: Line
    required: bool
    options: Annotated[tuple[Key, ...], Field(min_length=1, max_length=20, strict=False)]

    def accepts(self, value: Any) -> bool:
        return type(value) is str and value in self.options


class NumberListArgument(_Bounds):
    type: Literal["number_list"]
    description: Line
    required: bool
    max_items: Annotated[int, Field(ge=1, le=20)]

    def accepts(self, value: Any) -> bool:
        return type(value) is list and 1 <= len(value) <= self.max_items and all(map(self._in_range, value))


Argument = Annotated[
    NumberArgument | IntegerArgument | BooleanArgument | ChoiceArgument | NumberListArgument,
    Field(discriminator="type"),
]


# ── Output ───────────────────────────────────────────────────────────


class OutputField(_Strict):
    type: Literal["number", "integer", "boolean", "choice", "number_list"]
    description: Line
    required: bool
    options: Annotated[tuple[Key, ...], Field(max_length=20, strict=False)] = ()

    @model_validator(mode="after")
    def _options_only_for_a_choice(self):
        if bool(self.options) != (self.type == "choice"):
            raise ValueError("a choice needs options, and nothing else has them")
        return self

    def accepts(self, value: Any) -> bool:
        def number(v: Any) -> bool:
            return type(v) is int or (type(v) is float and math.isfinite(v))

        match self.type:
            case "number":
                return number(value)
            case "integer":
                return type(value) is int
            case "boolean":
                return type(value) is bool
            case "choice":
                return type(value) is str and value in self.options
        return type(value) is list and len(value) <= 1000 and all(map(number, value))


class Permissions(_Strict):
    network: Literal["none"]
    files: Literal["case_media_read_only"]


class Limits(_Strict):
    seconds: Annotated[int, Field(ge=1, le=MAX_SECONDS)]
    memory_mb: Annotated[int, Field(ge=128, le=MAX_MEMORY_MB)]


class ValidationStatus(_Strict):
    """`tested` means that a report with misses and false alarms exists in docs/tool_reports.

    It does not mean that the tool is reliable, and it does not raise the strength of evidence.
    """

    status: Literal["unvalidated", "tested"]
    report: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}-\d+\.\d+\.\d+$")] | None


class Provenance(_Strict):
    author: Line
    licence: Licence
    source: Literal["builtin"]


class Manifest(_Strict):
    id: Id
    version: Annotated[str, Field(pattern=r"^(0|[1-9]\d{0,3})(\.(0|[1-9]\d{0,3})){2}$")]
    category: Category
    media_types: Annotated[tuple[MediaType, ...], Field(min_length=1, strict=False)]
    summary: Line
    arguments: Annotated[dict[Key, Argument], Field(max_length=10)]
    output: Annotated[dict[Key, OutputField], Field(min_length=1, max_length=40)]
    text_output: Annotated[tuple[Key, ...], Field(max_length=20, strict=False)]  # text copied from the file
    artifact_types: Annotated[tuple[Literal["image/png", "application/json"], ...], Field(strict=False)]
    evidence_type: EvidenceType
    independence_group: Key
    cannot_show: Annotated[tuple[Line, ...], Field(min_length=1, max_length=8, strict=False)]
    validation: ValidationStatus
    permissions: Permissions
    limits: Limits
    provenance: Provenance

    @model_validator(mode="after")
    def _texts_are_plain(self):
        texts = [self.summary, self.provenance.author, *self.cannot_show]
        texts += [part.description for part in (*self.arguments.values(), *self.output.values())]
        for text in texts:
            _one_plain_line(text)
        return self

    @model_validator(mode="after")
    def _a_report_belongs_to_this_version(self):
        wanted = f"{self.id}-{self.version}" if self.validation.status == "tested" else None
        if self.validation.report != wanted:
            raise ValueError("a tested tool names the report of exactly this version, others name none")
        return self


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("a key appears twice")
    return result


def parse_json(data: bytes) -> Any:
    """Strict JSON: UTF-8, no repeated keys. Python would silently keep the last one."""
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError("the file is too large")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_no_repeated_keys)
    except (ValueError, RecursionError) as exc:
        raise ManifestError("the file is not valid JSON, or repeats a key") from exc


def describe_problems(exc: ValidationError) -> str:
    """Field names and rules only, never the values."""
    problems = [f"{'.'.join(map(str, e['loc'])) or 'the file'}: {e['msg']}" for e in exc.errors(include_input=False)]
    return "; ".join(problems[:5])


def parse_manifest(data: bytes) -> Manifest:
    content = parse_json(data)
    try:
        return Manifest.model_validate(content)
    except (ValidationError, RecursionError) as exc:
        text = describe_problems(exc) if isinstance(exc, ValidationError) else "too deeply nested"
        raise ManifestError(text) from exc


def check_arguments(manifest: Manifest, arguments: dict[str, Any]) -> None:
    if set(arguments) - set(manifest.arguments):
        raise ManifestError("The call has an argument that this tool does not know.")
    for name, wanted in manifest.arguments.items():
        if name not in arguments:
            if wanted.required:
                raise ManifestError(f"The argument '{name}' is missing.")
        elif not wanted.accepts(arguments[name]):
            raise ManifestError(f"The argument '{name}' has a value that is not allowed.")


def _plain_text(text: str) -> str:
    """Text from the file, without control, invisible or direction-changing characters."""
    kept = "".join(" " if c in "\t\n\r" else c for c in text)
    return "".join(c for c in kept if unicodedata.category(c)[0] != "C")[:MAX_TEXT]


def clean_output(manifest: Manifest, output: ToolOutput) -> ToolOutput:
    """The output with its texts cleaned. Raises if it is not what the manifest promises."""
    if len(output.observations) > MAX_OBSERVATIONS:
        raise ManifestError("too many observations")
    if any(a.media_type not in manifest.artifact_types for a in output.artifacts):
        raise ManifestError("an output file has a type that the manifest does not name")
    cleaned = []
    for item in output.observations:
        missing = {k for k, wanted in manifest.output.items() if wanted.required} - set(item.values)
        unknown = set(item.values) - set(manifest.output) | set(item.untrusted_text) - set(manifest.text_output)
        if missing or unknown or not all(manifest.output[k].accepts(v) for k, v in item.values.items()):
            raise ManifestError("an observation does not match the manifest")
        cleaned.append(Observation(
            values=item.values, untrusted_text={k: _plain_text(v) for k, v in item.untrusted_text.items()}))
    return ToolOutput(observations=tuple(cleaned), artifacts=output.artifacts)
