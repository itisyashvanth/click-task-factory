import os
import subprocess
import sys

import pytest

import click
from click.testing import CliRunner


def _header(expected, got):
    return f"Expected exit code {expected}, got {got}.\nOutput:\n"


def test_success_returns_same_result_and_unchanged():
    @click.command()
    def cli():
        click.echo("hi")

    runner = CliRunner()
    result = runner.invoke(cli)
    before = (result.exit_code, result.exception, result.output, result.return_value)
    returned = result.assert_exit_code(0)
    assert returned is result
    returned_kw = result.assert_exit_code(expected=0)
    assert returned_kw is result
    after = (result.exit_code, result.exception, result.output, result.return_value)
    assert before == after


def test_default_expected_zero_succeeds_including_sys_exit_zero():
    @click.command()
    def ok():
        click.echo("fine")

    @click.command()
    def exits_zero():
        sys.exit(0)

    @click.command()
    @click.pass_context
    def ctx_exits_zero(ctx):
        ctx.exit(0)

    runner = CliRunner()
    for cmd in (ok, exits_zero, ctx_exits_zero):
        result = runner.invoke(cmd)
        assert result.exit_code == 0
        assert result.assert_exit_code() is result


def test_default_raises_on_nonzero_with_exact_message():
    @click.command()
    @click.pass_context
    def cli(ctx):
        click.echo("partial")
        ctx.exit(2)

    result = CliRunner().invoke(cli)
    assert result.exit_code == 2
    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code()
    assert str(excinfo.value) == "Expected exit code 0, got 2.\nOutput:\npartial\n"


def test_no_output_placeholder():
    @click.command()
    def cli():
        pass

    result = CliRunner().invoke(cli)
    assert result.output == ""
    assert result.assert_exit_code() is result
    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code(1)
    assert str(excinfo.value) == "Expected exit code 1, got 0.\nOutput:\n(no output)"
    assert excinfo.value.__cause__ is None


def test_trailing_newline_kept_in_message():
    @click.command()
    def cli():
        click.echo("hello")

    result = CliRunner().invoke(cli)
    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code(2)
    assert str(excinfo.value) == "Expected exit code 2, got 0.\nOutput:\nhello\n"


def test_whitespace_only_output_not_treated_as_empty():
    @click.command()
    def cli():
        click.echo("")

    result = CliRunner().invoke(cli)
    assert result.output == "\n"
    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code(5)
    assert str(excinfo.value) == "Expected exit code 5, got 0.\nOutput:\n\n"
    assert "(no output)" not in str(excinfo.value)


def test_stderr_output_included():
    @click.command()
    @click.pass_context
    def cli(ctx):
        click.echo("to-stdout")
        click.echo("to-stderr", err=True)
        ctx.exit(4)

    result = CliRunner().invoke(cli)
    assert result.exit_code == 4
    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code()
    msg = str(excinfo.value)
    assert msg == _header(0, 4) + result.output
    assert "to-stderr" in msg
    assert "to-stdout" in msg


def test_usage_error_unknown_option():
    @click.command()
    def cli():
        click.echo("never")

    runner = CliRunner()
    result = runner.invoke(cli, ["--bad"])
    assert result.exit_code == 2
    assert result.assert_exit_code(2) is result

    chained = runner.invoke(cli, ["--bad"]).assert_exit_code(2)
    assert chained.exit_code == 2

    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code(0)
    msg = str(excinfo.value)
    assert msg == _header(0, 2) + result.output
    assert "No such option" in msg
    assert excinfo.value.__cause__ is None


def test_unhandled_exception_is_chained():
    @click.command()
    def cli():
        click.echo("before")
        raise ValueError("boom")

    result = CliRunner().invoke(cli)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code()
    err = excinfo.value
    assert err.__cause__ is result.exception
    assert str(err) == "Expected exit code 0, got 1.\nOutput:\nbefore\n"
    assert "Traceback" not in str(err)
    assert "boom" not in str(err)


def test_matching_exit_code_wins_over_exception():
    @click.command()
    def cli():
        raise RuntimeError("bad")

    result = CliRunner().invoke(cli)
    assert result.exit_code == 1
    assert result.exception is not None
    assert result.assert_exit_code(1) is result


def test_ctx_exit_and_sys_exit_int_not_chained():
    @click.command()
    @click.pass_context
    def ctx_cli(ctx):
        ctx.exit(3)

    @click.command()
    def sys_cli():
        sys.exit(5)

    runner = CliRunner()
    r1 = runner.invoke(ctx_cli)
    assert r1.exit_code == 3
    with pytest.raises(AssertionError) as excinfo:
        r1.assert_exit_code()
    assert excinfo.value.__cause__ is None
    assert str(excinfo.value) == "Expected exit code 0, got 3.\nOutput:\n(no output)"

    r2 = runner.invoke(sys_cli)
    assert r2.exit_code == 5
    assert isinstance(r2.exception, SystemExit)
    with pytest.raises(AssertionError) as excinfo2:
        r2.assert_exit_code(0)
    assert excinfo2.value.__cause__ is None
    assert str(excinfo2.value) == "Expected exit code 0, got 5.\nOutput:\n(no output)"
    assert r2.assert_exit_code(5) is r2


def test_sys_exit_string_message_not_chained():
    @click.command()
    def cli():
        sys.exit("some message")

    result = CliRunner().invoke(cli)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    with pytest.raises(AssertionError) as excinfo:
        result.assert_exit_code(0)
    msg = str(excinfo.value)
    assert msg == _header(0, 1) + result.output
    assert "some message" in msg
    assert excinfo.value.__cause__ is None


def test_works_on_directly_constructed_result():
    from click.testing import Result

    runner = CliRunner()
    r = Result(runner, b"out\n", b"", b"out\n", None, 3, None)
    assert r.assert_exit_code(3) is r
    with pytest.raises(AssertionError) as excinfo:
        r.assert_exit_code(0)
    assert str(excinfo.value) == "Expected exit code 0, got 3.\nOutput:\nout\n"
    assert excinfo.value.__cause__ is None

    exc = RuntimeError("x")
    r2 = Result(runner, b"", b"", b"", None, 1, exc)
    with pytest.raises(AssertionError) as excinfo2:
        r2.assert_exit_code()
    assert excinfo2.value.__cause__ is exc
    assert str(excinfo2.value) == "Expected exit code 0, got 1.\nOutput:\n(no output)"

    sysexc = SystemExit(7)
    r3 = Result(runner, b"", b"", b"", None, 7, sysexc)
    with pytest.raises(AssertionError) as excinfo3:
        r3.assert_exit_code()
    assert excinfo3.value.__cause__ is None


def test_chaining_output_after_invoke():
    @click.command()
    def cli():
        click.echo("chained")

    output = CliRunner().invoke(cli).assert_exit_code().output
    assert output == "chained\n"


def test_raises_under_python_optimize(tmp_path):
    script = tmp_path / "check_optimize.py"
    script.write_text(
        "from click.testing import CliRunner, Result\n"
        "r = Result(CliRunner(), b'', b'', b'', None, 2, None)\n"
        "try:\n"
        "    r.assert_exit_code(0)\n"
        "except AssertionError as e:\n"
        "    print('RAISED:' + repr(str(e)))\n"
        "else:\n"
        "    print('NOT RAISED')\n"
    )
    click_parent = os.path.dirname(os.path.dirname(os.path.abspath(click.__file__)))
    env = dict(os.environ)
    paths = [click_parent] + [p for p in sys.path if p]
    env["PYTHONPATH"] = os.pathsep.join(paths)
    proc = subprocess.run(
        [sys.executable, "-O", str(script)],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(tmp_path),
    )
    expected = "RAISED:" + repr("Expected exit code 0, got 2.\nOutput:\n(no output)")
    assert expected in proc.stdout, proc.stdout + proc.stderr
