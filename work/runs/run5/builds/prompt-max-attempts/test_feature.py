import decimal
import enum
import re

import pytest

import click
from click.testing import CliRunner


def _invoke(body, input):
    """Run ``body`` inside a command (non-standalone) and return the result."""
    calls = []

    @click.command()
    def cmd():
        rv = body()
        calls.append(rv)
        click.echo(f"RESULT={rv!r}")

    runner = CliRunner()
    result = runner.invoke(cmd, input=input, standalone_mode=False)
    return result, calls


def _assert_plain_abort(result):
    exc = result.exception
    assert exc is not None
    assert type(exc) is click.Abort
    assert exc.__cause__ is None
    assert exc.__context__ is None or exc.__suppress_context__


def test_prompt_and_confirm_unlimited_when_max_attempts_none():
    def body():
        v = click.prompt("Num", type=int, max_attempts=None)
        c = click.confirm("Ok", max_attempts=None)
        return (v, c)

    result, _ = _invoke(body, "a\nb\nc\nd\ne\n7\nx\nmaybe\nz\nq\ny\n")
    assert result.exception is None, result.output
    assert "RESULT=(7, True)" in result.stdout
    assert result.stdout.count("is not a valid integer.") == 5
    assert result.stdout.count("Error: invalid input") == 4


def test_prompt_aborts_after_max_attempts_exact_output():
    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, max_attempts=2), "abc\nxyz\n42\n"
    )
    _assert_plain_abort(result)
    assert calls == []
    assert result.stdout == (
        "Port: abc\n"
        "Error: 'abc' is not a valid integer.\n"
        "Port: xyz\n"
        "Error: 'xyz' is not a valid integer.\n"
    )

    # max_attempts=1: first invalid answer prints its error then aborts.
    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, max_attempts=1), "abc\n5\n"
    )
    _assert_plain_abort(result)
    assert calls == []
    assert result.stdout == "Port: abc\nError: 'abc' is not a valid integer.\n"


def test_prompt_valid_answer_within_limit_and_eof():
    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, max_attempts=2), "abc\n42\n"
    )
    assert result.exception is None, result.output
    assert calls == [42]
    assert result.stdout.count("Error:") == 1

    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, max_attempts=1), "8\n"
    )
    assert result.exception is None
    assert calls == [8]
    assert "Error:" not in result.stdout

    # Input runs out before the limit is reached: Abort as today.
    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, max_attempts=3), "abc\n"
    )
    assert isinstance(result.exception, click.Abort)
    assert calls == []
    assert result.stdout.count("Error:") == 1


def test_confirmation_mismatch_counts_and_shared_per_call_counter():
    result, calls = _invoke(
        lambda: click.prompt("Pw", confirmation_prompt=True, max_attempts=1),
        "a\nb\na\na\n",
    )
    _assert_plain_abort(result)
    assert calls == []
    assert result.stdout.count("Error: The two entered values do not match.") == 1

    result, calls = _invoke(
        lambda: click.prompt("Pw", confirmation_prompt=True, max_attempts=2),
        "a\nb\nc\nc\n",
    )
    assert result.exception is None, result.output
    assert calls == ["c"]

    # Conversion failure + mismatch add to the same counter.
    result, calls = _invoke(
        lambda: click.prompt(
            "N", type=int, confirmation_prompt=True, max_attempts=2
        ),
        "abc\n1\n2\n3\n3\n",
    )
    _assert_plain_abort(result)
    assert calls == []
    assert result.stdout.count("Error: 'abc' is not a valid integer.") == 1
    assert result.stdout.count("Error: The two entered values do not match.") == 1

    # The counter is per call.
    def body():
        a = click.prompt("A", type=int, max_attempts=2)
        b = click.prompt("B", type=int, max_attempts=2)
        return (a, b)

    result, calls = _invoke(body, "x\n1\ny\n2\n")
    assert result.exception is None, result.output
    assert calls == [(1, 2)]


def test_empty_input_does_not_count():
    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, max_attempts=1), "\n\n5\n"
    )
    assert result.exception is None, result.output
    assert calls == [5]
    assert "Error" not in result.output

    # Empty confirmation input is silently re-asked and does not count.
    result, calls = _invoke(
        lambda: click.prompt("Pw", confirmation_prompt=True, max_attempts=1),
        "a\n\na\n",
    )
    assert result.exception is None, result.output
    assert calls == ["a"]
    assert "Error" not in result.output


def test_confirm_max_attempts():
    result, calls = _invoke(lambda: click.confirm("Go", max_attempts=2), "x\nz\ny\n")
    _assert_plain_abort(result)
    assert calls == []
    assert result.stdout.count("Error: invalid input") == 2
    assert result.stdout.count("Go [y/N]:") == 2

    result, calls = _invoke(lambda: click.confirm("Go", max_attempts=2), "x\ny\n")
    assert result.exception is None, result.output
    assert calls == [True]
    assert result.stdout.count("Error: invalid input") == 1

    result, calls = _invoke(
        lambda: click.confirm("Go", default=None, max_attempts=1), "\ny\n"
    )
    _assert_plain_abort(result)
    assert calls == []
    assert result.stdout.count("Error: invalid input") == 1


def test_confirm_valid_answers_never_count():
    result, calls = _invoke(
        lambda: click.confirm("Go", abort=True, max_attempts=1), "n\n"
    )
    assert isinstance(result.exception, click.Abort)
    assert calls == []
    assert "Error" not in result.output

    def body():
        return [click.confirm("Go", max_attempts=1) for _ in range(3)]

    result, calls = _invoke(body, "y\nn\n\n")
    assert result.exception is None, result.output
    assert calls == [[True, False, False]]
    assert "Error" not in result.output


def test_max_attempts_value_error_before_any_output(capsys):
    for value in (0, -1, -5):
        with pytest.raises(ValueError) as e:
            click.prompt("Port", type=int, max_attempts=value)
        assert str(e.value) == "max_attempts must be at least 1."
        with pytest.raises(ValueError) as e:
            click.confirm("Go", max_attempts=value)
        assert str(e.value) == "max_attempts must be at least 1."

    # Validation precedes convert_type: an unusable type does not win.
    with pytest.raises(ValueError) as e:
        click.prompt("Port", type=click.ParamType, max_attempts=0)
    assert str(e.value) == "max_attempts must be at least 1."

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_max_attempts_type_error_before_any_output(capsys):
    for value in (True, False, 2.5, 2.0, 0.0, "3", decimal.Decimal("2")):
        with pytest.raises(TypeError) as e:
            click.prompt("Port", type=int, max_attempts=value)
        assert str(e.value) == "max_attempts must be an integer or None."
        with pytest.raises(TypeError) as e:
            click.confirm("Go", max_attempts=value)
        assert str(e.value) == "max_attempts must be an integer or None."

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""

    class N(enum.IntEnum):
        TWO = 2

    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, max_attempts=N.TWO), "x\n5\n"
    )
    assert result.exception is None, result.output
    assert calls == [5]

    result, calls = _invoke(
        lambda: click.confirm("Go", max_attempts=N.TWO), "x\nz\n"
    )
    assert isinstance(result.exception, click.Abort)


def test_option_prompt_max_attempts_callback_and_conversion():
    ran = []

    def even(ctx, param, value):
        if value is not None and value % 2:
            raise click.BadParameter("must be even")
        return value

    @click.command()
    @click.option("--n", type=int, prompt=True, callback=even, prompt_max_attempts=2)
    def cmd(n):
        ran.append(n)
        click.echo(f"n={n}")

    runner = CliRunner()
    result = runner.invoke(cmd, [], input="3\n5\n4\n")
    assert result.exit_code == 1, result.output
    assert result.stdout.count("Error: must be even") == 2
    assert "Aborted!" in result.stderr
    assert "Invalid value" not in result.output
    assert "Usage:" not in result.output
    assert ran == []

    ran.clear()
    result = runner.invoke(cmd, [], input="abc\n4\n")
    assert result.exit_code == 0, result.output
    assert "Error: 'abc' is not a valid integer." in result.stdout
    assert "n=4" in result.stdout
    assert ran == [4]

    ran.clear()
    result = runner.invoke(cmd, [], input="abc\nxyz\n4\n")
    assert result.exit_code == 1
    assert "Aborted!" in result.stderr
    assert ran == []

    # Confirmation mismatch on an option counts too.
    @click.command()
    @click.option("--pw", prompt=True, confirmation_prompt=True, prompt_max_attempts=1)
    def cmd2(pw):
        ran.append(pw)

    ran.clear()
    result = runner.invoke(cmd2, [], input="a\nb\na\na\n")
    assert result.exit_code == 1
    assert result.stdout.count("Error: The two entered values do not match.") == 1
    assert "Aborted!" in result.stderr
    assert ran == []


def test_option_prompt_max_attempts_attribute_and_info_dict():
    assert click.Option(["--y"]).prompt_max_attempts is None
    opt = click.Option(["--x"], prompt=True, type=int, prompt_max_attempts=3)
    assert opt.prompt_max_attempts == 3

    info = opt.to_info_dict()
    plain = click.Option(["--x"], prompt=True, type=int).to_info_dict()
    assert "prompt_max_attempts" not in info
    assert info == plain

    @click.command()
    @click.option("--n", type=int, default=7, prompt_max_attempts=3)
    def cmd(n):
        click.echo(f"n={n}")

    assert cmd.params[0].prompt_max_attempts == 3
    result = CliRunner().invoke(cmd, [])
    assert result.exit_code == 0, result.output
    assert result.output == "n=7\n"


def test_bool_flag_prompt_max_attempts():
    ran = []

    @click.command()
    @click.option("--flag", is_flag=True, prompt=True, prompt_max_attempts=2)
    def cmd(flag):
        ran.append(flag)
        click.echo(f"flag={flag}")

    runner = CliRunner()
    result = runner.invoke(cmd, [], input="maybe\nperhaps\ny\n")
    assert result.exit_code == 1, result.output
    assert result.stdout.count("Error: invalid input") == 2
    assert "Aborted!" in result.stderr
    assert ran == []

    result = runner.invoke(cmd, [], input="maybe\ny\n")
    assert result.exit_code == 0, result.output
    assert result.stdout.count("Error: invalid input") == 1
    assert ran == [True]
    assert "flag=True" in result.stdout


def test_option_prompt_max_attempts_validation():
    for kwargs in (
        {"prompt_max_attempts": 0},
        {"prompt_max_attempts": -1, "prompt": True},
    ):
        with pytest.raises(ValueError) as e:
            click.Option(["--x"], **kwargs)
        assert str(e.value) == "prompt_max_attempts must be at least 1."

    with pytest.raises(ValueError) as e:

        @click.option("--x", prompt_max_attempts=-1)
        def f(x):
            pass

    assert str(e.value) == "prompt_max_attempts must be at least 1."

    for value in (1.5, "2", True, False, 0.0, 3.0):
        for prompt in (None, True):
            kw = {"prompt_max_attempts": value}
            if prompt:
                kw["prompt"] = True
            with pytest.raises(TypeError) as e:
                click.Option(["--x"], **kw)
            assert str(e.value) == "prompt_max_attempts must be an integer or None."

    # Precedence over other invalid Option arguments.
    with pytest.raises(ValueError) as e:
        click.Option(["--x"], nargs=-1, prompt_max_attempts=0)
    assert str(e.value) == "prompt_max_attempts must be at least 1."

    with pytest.raises(TypeError) as e:
        click.Option(
            ["--x"], is_flag=True, multiple=True, prompt_max_attempts=True
        )
    assert str(e.value) == "prompt_max_attempts must be an integer or None."

    with pytest.raises(TypeError) as e:
        click.Option([], prompt_max_attempts="2")
    assert str(e.value) == "prompt_max_attempts must be an integer or None."


def test_hidden_input_and_err_stream_preserved():
    result, calls = _invoke(
        lambda: click.prompt("Secret", type=int, hide_input=True, max_attempts=1),
        "hunter2\n5\n",
    )
    _assert_plain_abort(result)
    assert calls == []
    assert "hunter2" not in result.output
    assert result.output.count("Error:") == 1

    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, err=True, max_attempts=1), "abc\n"
    )
    _assert_plain_abort(result)
    assert "Error: 'abc' is not a valid integer." in result.stderr
    assert "Error:" not in result.stdout

    result, calls = _invoke(
        lambda: click.confirm("Go", err=True, max_attempts=1), "x\n"
    )
    _assert_plain_abort(result)
    assert "Error: invalid input" in result.stderr
    assert "Error:" not in result.stdout


def _first_directive(doc):
    m = re.search(r"\.\. version(?:changed|added)::\s*(\S+)", doc)
    assert m is not None
    return m.group(1)


def test_docstrings_document_new_parameters():
    pdoc = click.prompt.__doc__
    assert ":param max_attempts:" in pdoc
    assert pdoc.index(":param max_attempts:") > pdoc.index(":param show_choices:")
    assert _first_directive(pdoc) == "8.6.0"
    assert re.search(
        r"\.\. versionchanged:: 8\.6\.0\s+Added the ``max_attempts`` parameter\.",
        pdoc,
    )

    cdoc = click.confirm.__doc__
    assert ":param max_attempts:" in cdoc
    assert cdoc.index(":param max_attempts:") > cdoc.index(":param err:")
    assert _first_directive(cdoc) == "8.6.0"
    assert re.search(
        r"\.\. versionchanged:: 8\.6\.0\s+Added the ``max_attempts`` parameter\.",
        cdoc,
    )

    odoc = click.Option.__doc__
    assert ":param prompt_max_attempts:" in odoc
    assert _first_directive(odoc) == "8.6.0"
    assert re.search(
        r"\.\. versionchanged:: 8\.6\.0\s+Added the ``prompt_max_attempts`` "
        r"parameter\.",
        odoc,
    )


def test_value_proc_errors_and_default_conversion():
    def vp(v):
        if v == "boom":
            raise RuntimeError("boom")
        if v == "bp":
            raise click.BadParameter("nope")
        if v != "ok":
            raise click.UsageError(f"bad {v}")
        return v

    # Caller-supplied value_proc raising UsageError / BadParameter counts.
    result, calls = _invoke(
        lambda: click.prompt("V", value_proc=vp, max_attempts=2), "a\nbp\nok\n"
    )
    _assert_plain_abort(result)
    assert calls == []
    assert "Error: bad a" in result.stdout
    assert "Error: nope" in result.stdout
    assert "Invalid value" not in result.output

    # Non-UsageError propagates immediately and is not counted.
    result, calls = _invoke(
        lambda: click.prompt("V", value_proc=vp, max_attempts=3), "boom\nok\n"
    )
    assert type(result.exception) is RuntimeError
    assert result.stdout.count("V:") == 1

    def cb(ctx, param, value):
        raise RuntimeError("cb boom")

    @click.command()
    @click.option("--n", type=int, prompt=True, callback=cb, prompt_max_attempts=3)
    def cmd(n):
        pass

    result = CliRunner().invoke(cmd, [], input="1\n2\n", standalone_mode=False)
    assert type(result.exception) is RuntimeError
    assert result.stdout.count("N:") == 1

    # A default that fails conversion counts as a failed attempt.
    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, default="abc", max_attempts=1),
        "\n5\n",
    )
    _assert_plain_abort(result)
    assert result.stdout.count("Error: 'abc' is not a valid integer.") == 1

    result, calls = _invoke(
        lambda: click.prompt("Port", type=int, default="abc", max_attempts=2),
        "\n5\n",
    )
    assert result.exception is None, result.output
    assert calls == [5]


def test_hidden_prompt_input_runs_out_before_limit_aborts():
    # hide_input=True: the limit works the same and input running out
    # before the limit is reached raises Abort as today.
    result, calls = _invoke(
        lambda: click.prompt("Secret", type=int, hide_input=True, max_attempts=3),
        "hunter2\n",
    )
    assert isinstance(result.exception, click.Abort)
    assert calls == []
    assert "hunter2" not in result.output
    assert result.output.count("Error:") == 1

    # No input at all.
    result, calls = _invoke(
        lambda: click.prompt("Secret", hide_input=True, max_attempts=2), ""
    )
    assert isinstance(result.exception, click.Abort)
    assert calls == []
    assert "Error:" not in result.output


def test_hidden_confirmation_prompt_input_runs_out_before_limit_aborts():
    result, calls = _invoke(
        lambda: click.prompt(
            "Pw", hide_input=True, confirmation_prompt=True, max_attempts=3
        ),
        "a\nb\n",
    )
    assert isinstance(result.exception, click.Abort)
    assert calls == []
    assert result.output.count("Error: The two entered values do not match.") == 1
    assert "a\n" not in result.stdout.replace("Pw", "")


def test_hidden_option_prompt_input_runs_out_aborted_exit_1():
    ran = []

    @click.command()
    @click.option(
        "--secret", type=int, prompt=True, hide_input=True, prompt_max_attempts=3
    )
    def cmd(secret):
        ran.append(secret)

    result = CliRunner().invoke(cmd, [], input="abc\n")
    assert result.exit_code == 1, result.output
    assert "Aborted!" in result.stderr
    assert result.stdout.count("Error:") == 1
    assert "abc" not in result.output
    assert ran == []
