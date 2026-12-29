# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Unit tests for tools schema generation."""

from collections import abc
from typing import (  # noqa: UP035 - the typing spellings are what is tested
    Annotated,
    Any,
    Dict,
    List,
    Mapping,
    NotRequired,
    Optional,
    Sequence,
    TypedDict,
    Union,
)

import pytest
from pydantic import BaseModel

from locus.tools.context import ToolContext
from locus.tools.decorator import tool
from locus.tools.schema import (
    _is_tool_context,
    _parse_docstring_params,
    generate_schema,
    pydantic_to_json_schema,
    python_type_to_json_type,
)


class TestPythonTypeToJsonType:
    """Tests for python_type_to_json_type function."""

    def test_none_type(self):
        """Test NoneType conversion."""
        result = python_type_to_json_type(type(None))
        assert result == {"type": "null"}

    def test_optional_type(self):
        """Test Optional[X] conversion."""
        # Exercising the typing-module spelling deliberately — user
        # tools that still use `Optional[X]` must resolve the same way
        # as `X | None`. Parallel X|None coverage is in test_modern_union_*.
        result = python_type_to_json_type(Optional[str])  # noqa: UP045
        assert result == {"type": "string"}

    def test_union_multiple_types(self):
        """Test Union of multiple non-None types."""
        result = python_type_to_json_type(Union[str, int])  # noqa: UP007
        assert "anyOf" in result

    def test_list_without_args(self):
        """A bare list is an array, with no limit on its items."""
        result = python_type_to_json_type(list)
        assert result == {"type": "array"}

    def test_list_with_args(self):
        """Test list with type argument."""
        result = python_type_to_json_type(list[str])
        assert result == {"type": "array", "items": {"type": "string"}}

    def test_dict_without_args(self):
        """A bare dict is an object, with no limit on its values."""
        result = python_type_to_json_type(dict)
        assert result == {"type": "object"}

    def test_dict_with_args(self):
        """Test dict with type arguments."""
        result = python_type_to_json_type(dict[str, int])
        assert result == {"type": "object", "additionalProperties": {"type": "integer"}}

    def test_tuple_without_args(self):
        """A bare tuple is an array."""
        result = python_type_to_json_type(tuple)
        assert result == {"type": "array"}

    def test_tuple_of_any_length(self):
        """tuple[X, ...] is an array of X, not a pair of X and a string."""
        result = python_type_to_json_type(tuple[int, ...])
        assert result == {"type": "array", "items": {"type": "integer"}}

    def test_list_of_dicts(self):
        """A list of dicts is an array of objects."""
        result = python_type_to_json_type(list[dict])
        assert result == {"type": "array", "items": {"type": "object"}}

    def test_dict_of_dicts(self):
        """The values of a dict of dicts are objects."""
        result = python_type_to_json_type(dict[str, dict])
        assert result == {"type": "object", "additionalProperties": {"type": "object"}}

    def test_any_puts_no_limit_on_what_a_container_holds(self):
        """dict[str, Any] is a bare object, list[Any] a bare array."""
        assert python_type_to_json_type(dict[str, Any]) == {"type": "object"}
        assert python_type_to_json_type(list[Any]) == {"type": "array"}

    @pytest.mark.parametrize(
        ("hint", "expected"),
        [
            (Dict, {"type": "object"}),  # noqa: UP006
            (List, {"type": "array"}),  # noqa: UP006
            (List[dict], {"type": "array", "items": {"type": "object"}}),  # noqa: UP006
            (Mapping, {"type": "object"}),
            (abc.Mapping, {"type": "object"}),
            (abc.MutableMapping, {"type": "object"}),
            (
                Mapping[str, int],
                {"type": "object", "additionalProperties": {"type": "integer"}},
            ),
            (Sequence, {"type": "array"}),
            (abc.Sequence, {"type": "array"}),
            (Sequence[int], {"type": "array", "items": {"type": "integer"}}),
            (set, {"type": "array"}),
            (set[int], {"type": "array", "items": {"type": "integer"}}),
            (frozenset[str], {"type": "array", "items": {"type": "string"}}),
        ],
    )
    def test_other_spellings_of_a_container(self, hint, expected):
        """A mapping is an object and a sequence or a set an array, however it is spelled."""
        assert python_type_to_json_type(hint) == expected

    def test_optional_dict(self):
        """Optional[dict] is described as the dict."""
        result = python_type_to_json_type(Optional[dict])  # noqa: UP045
        assert result == {"type": "object"}

    @pytest.mark.parametrize(
        ("hint", "expected"),
        [
            (str | None, {"type": "string"}),
            (int | None, {"type": "integer"}),
            (dict | None, {"type": "object"}),
            (list[dict] | None, {"type": "array", "items": {"type": "object"}}),
        ],
    )
    def test_modern_union_with_none(self, hint, expected):
        """X | None is described as X, as Optional[X] is."""
        assert python_type_to_json_type(hint) == expected

    def test_modern_union_multiple_types(self):
        """X | Y is described as Union[X, Y] is."""
        result = python_type_to_json_type(int | str)
        assert result == python_type_to_json_type(Union[int, str])  # noqa: UP007
        assert result == {"anyOf": [{"type": "integer"}, {"type": "string"}]}

    def test_annotated_is_described_as_its_type(self):
        """Annotated[X, ...] is described as X."""
        assert python_type_to_json_type(Annotated[dict, "a note"]) == {"type": "object"}
        assert python_type_to_json_type(Annotated[int, "a note"]) == {"type": "integer"}

    def test_typed_dict(self):
        """A TypedDict is an object with its keys, the required ones named."""

        class Pick(TypedDict):
            title: str
            score: int
            why: NotRequired[str]

        result = python_type_to_json_type(Pick)
        assert result == {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "score": {"type": "integer"},
                "why": {"type": "string"},
            },
            "required": ["title", "score"],
        }
        assert python_type_to_json_type(list[Pick]) == {"type": "array", "items": result}

    def test_typed_dict_with_a_key_type_that_cannot_be_looked_up(self):
        """A TypedDict whose key names a type nobody defined is still an object."""
        unknown = "Nobody" + "DefinedThis"
        loose = TypedDict("loose", {"owner": unknown})  # noqa: UP013 - a made-up type name

        assert python_type_to_json_type(loose) == {"type": "object"}

    def test_tuple_with_args(self):
        """Test tuple with type arguments."""
        result = python_type_to_json_type(tuple[str, int])
        assert result["type"] == "array"
        assert "prefixItems" in result
        assert len(result["prefixItems"]) == 2

    def test_pydantic_model(self):
        """Test Pydantic model conversion."""

        class MyModel(BaseModel):
            name: str
            age: int

        result = python_type_to_json_type(MyModel)
        assert "properties" in result

    def test_str_type(self):
        """Test string type conversion."""
        result = python_type_to_json_type(str)
        assert result == {"type": "string"}

    def test_int_type(self):
        """Test integer type conversion."""
        result = python_type_to_json_type(int)
        assert result == {"type": "integer"}

    def test_float_type(self):
        """Test float type conversion."""
        result = python_type_to_json_type(float)
        assert result == {"type": "number"}

    def test_bool_type(self):
        """Test boolean type conversion."""
        result = python_type_to_json_type(bool)
        assert result == {"type": "boolean"}

    def test_bytes_type(self):
        """Test bytes type conversion."""
        result = python_type_to_json_type(bytes)
        assert result == {"type": "string", "contentEncoding": "base64"}

    def test_unknown_type(self):
        """Test unknown type defaults to string."""

        class CustomClass:
            pass

        result = python_type_to_json_type(CustomClass)
        assert result == {"type": "string"}


class TestPydanticToJsonSchema:
    """Tests for pydantic_to_json_schema function."""

    def test_simple_model(self):
        """Test converting simple Pydantic model."""

        class Person(BaseModel):
            name: str
            age: int

        result = pydantic_to_json_schema(Person)
        assert "properties" in result
        assert "name" in result["properties"]
        assert "age" in result["properties"]


class TestGenerateSchema:
    """Tests for generate_schema function."""

    def test_simple_function(self):
        """Test generating schema for simple function."""

        def greet(name: str) -> str:
            """Greet a person."""
            return f"Hello, {name}!"

        result = generate_schema(greet)
        assert result["type"] == "function"
        assert result["function"]["name"] == "greet"
        assert result["function"]["description"] == "Greet a person."
        assert "name" in result["function"]["parameters"]["properties"]

    def test_function_with_default(self):
        """Test generating schema for function with default."""

        def greet(name: str, greeting: str = "Hello") -> str:
            """Greet someone."""
            return f"{greeting}, {name}!"

        result = generate_schema(greet)
        params = result["function"]["parameters"]
        assert "name" in params["required"]
        assert "greeting" not in params["required"]
        assert params["properties"]["greeting"]["default"] == "Hello"

    def test_function_with_custom_description(self):
        """Test generating schema with custom description."""

        def greet(name: str) -> str:
            """Original description."""
            return f"Hello, {name}!"

        result = generate_schema(greet, description="Custom description")
        assert result["function"]["description"] == "Custom description"

    def test_function_without_docstring(self):
        """Test generating schema for function without docstring."""

        def my_func(x: int) -> int:
            return x * 2

        result = generate_schema(my_func)
        assert "my_func" in result["function"]["description"]

    def test_function_skips_self_cls(self):
        """Test that self and cls parameters are skipped."""

        def method(self, name: str) -> str:
            """Method."""
            return name

        result = generate_schema(method)
        assert "self" not in result["function"]["parameters"]["properties"]

    def test_function_skips_context(self):
        """Test that context parameters are skipped."""

        def tool_fn(name: str, ctx: ToolContext) -> str:
            """Tool function."""
            return name

        result = generate_schema(tool_fn)
        assert "ctx" not in result["function"]["parameters"]["properties"]

    def test_dict_parameters_are_objects(self):
        """A dict or list[dict] parameter is described as an object, not a string."""

        def choose(pick: dict, picks: list[dict], extra: dict | None = None) -> dict:
            """Choose some titles.

            Args:
                pick: The title chosen.
                picks: The titles chosen, each with a title and a reason.
                extra: More about the choice.
            """
            return {}

        params = generate_schema(choose)["function"]["parameters"]
        assert params["properties"] == {
            "pick": {"type": "object", "description": "The title chosen."},
            "picks": {
                "type": "array",
                "items": {"type": "object"},
                "description": "The titles chosen, each with a title and a reason.",
            },
            "extra": {"type": "object", "description": "More about the choice.", "default": None},
        }
        assert params["required"] == ["pick", "picks"]

    def test_annotations_written_as_text(self):
        """An annotation kept as text, as a module with postponed annotations has it."""

        def choose(picks: "list[dict]", limit: "int | None" = None) -> dict:
            """Choose some titles."""
            return {}

        props = generate_schema(choose)["function"]["parameters"]["properties"]
        assert props["picks"] == {"type": "array", "items": {"type": "object"}}
        assert props["limit"] == {"type": "integer", "default": None}

    def test_tool_with_dict_parameters(self):
        """The schema a decorated tool sends a model says object where the tool takes one."""

        @tool
        def with_dicts(picks: list[dict]) -> dict:
            """Choose some titles.

            Args:
                picks: The titles chosen, each with a title and a reason.
            """
            return {}

        @tool
        def with_one_dict(pick: dict) -> dict:
            """Choose a title.

            Args:
                pick: The title chosen.
            """
            return {}

        many = with_dicts.to_openai_schema()["function"]["parameters"]["properties"]
        one = with_one_dict.to_openai_schema()["function"]["parameters"]["properties"]
        assert many["picks"]["type"] == "array"
        assert many["picks"]["items"] == {"type": "object"}
        assert one["pick"]["type"] == "object"

    def test_function_with_docstring_params(self):
        """Test parsing parameter descriptions from docstring."""

        def greet(name: str, age: int) -> str:
            """Greet a person.

            Args:
                name: The person's name
                age: The person's age
            """
            return f"Hello {name}, you are {age}"

        result = generate_schema(greet)
        props = result["function"]["parameters"]["properties"]
        assert props["name"]["description"] == "The person's name"
        assert props["age"]["description"] == "The person's age"


class TestIsToolContext:
    """Tests for _is_tool_context function."""

    def test_tool_context_type(self):
        """Test with ToolContext type."""
        assert _is_tool_context(ToolContext) is True

    def test_optional_tool_context(self):
        """Test with Optional[ToolContext]."""
        # Typing-module spelling — user tools using `Optional[ToolContext]`
        # must be recognised identically to `ToolContext | None`.
        assert _is_tool_context(Optional[ToolContext]) is True  # noqa: UP045

    def test_modern_optional_tool_context(self):
        """ToolContext | None is recognised as Optional[ToolContext] is."""
        assert _is_tool_context(ToolContext | None) is True

    def test_non_context_type(self):
        """Test with non-context type."""
        assert _is_tool_context(str) is False

    def test_non_type_hint(self):
        """Test with non-type hint."""
        assert _is_tool_context("str") is False


class TestParseDocstringParams:
    """Tests for _parse_docstring_params function."""

    def test_no_docstring(self):
        """Test function without docstring."""

        def no_doc():
            pass

        result = _parse_docstring_params(no_doc)
        assert result == {}

    def test_docstring_with_args_section(self):
        """Test docstring with Args section."""

        def func():
            """Description.

            Args:
                name: The name
                value: The value
            """

        result = _parse_docstring_params(func)
        assert result["name"] == "The name"
        assert result["value"] == "The value"

    def test_docstring_with_typed_params(self):
        """Test docstring with type annotations in params."""

        def func():
            """Description.

            Args:
                name (str): The name parameter
                count (int): The count parameter
            """

        result = _parse_docstring_params(func)
        assert result["name"] == "The name parameter"
        assert result["count"] == "The count parameter"

    def test_docstring_ends_args_section(self):
        """Test docstring that ends Args section."""

        def func():
            """Description.

            Args:
                name: The name

            Returns:
                Something
            """

        result = _parse_docstring_params(func)
        assert "name" in result
        # Should not parse Returns as a param
        assert "Returns" not in result
