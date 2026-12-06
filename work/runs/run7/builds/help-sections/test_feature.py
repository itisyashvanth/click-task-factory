import collections.abc
import re
import types

import pytest

import click
from click.testing import CliRunner

W = {"terminal_width": 80, "max_content_width": 80}


def _ctx(cmd, **extra):
    settings = dict(cmd.context_settings)
    settings.update(extra)
    return click.Context(cmd, info_name=cmd.name, **settings)


def _raises(exc, msg, func, *args, **kwargs):
    with pytest.raises(exc) as ei:
        func(*args, **kwargs)
    assert str(ei.value) == msg


def test_help_section_construction_and_validation():
    assert click.Option(["--x"], help_section="Network").help_section == "Network"
    assert click.Option(["--y"]).help_section is None
    assert click.Option(["--z"], help_section=" Network").help_section == " Network"
    assert click.Command("c", help_section="network").help_section == "network"
    assert click.Command("c").help_section is None
    assert click.Group("g", help_section="Mgmt").help_section == "Mgmt"
    assert click.CommandCollection("cc", help_section="Coll").help_section == "Coll"
    for blank in ("", "  ", "\t\n"):
        assert click.Option(["--b"], help_section=blank).help_section is None
        assert click.Command("c", help_section=blank).help_section is None
        assert click.Group("g", help_section=blank).help_section is None

    class S(str):
        pass

    assert click.Option(["--s"], help_section=S("Sub")).help_section == "Sub"

    for bad in (1, b"x", ["A"]):
        with pytest.raises(TypeError):
            click.Option(["--x"], help_section=bad)
        with pytest.raises(TypeError):
            click.Command("c", help_section=bad)
        with pytest.raises(TypeError):
            click.Group("g", help_section=bad)

    with pytest.raises(TypeError) as ei:
        click.Option(["--x"], help_section=1, nargs=-1)
    assert "nargs" not in str(ei.value)

    @click.command(help_section="Tools")
    @click.option("--v", help_section="Verbose")
    def tool(v):
        pass

    assert tool.help_section == "Tools"
    assert tool.params[0].help_section == "Verbose"

    with pytest.raises(TypeError, match="help_section"):
        click.Argument(["x"], help_section="A")
    with pytest.raises(TypeError, match="help_section"):

        @click.argument("x", help_section="A")
        def f(x):
            pass


def _docker_cli(**settings):
    @click.group(context_settings={**W, **settings})
    @click.option("--debug", is_flag=True, help="Enable debug.")
    @click.option("--proxy", help_section="Network", help="Proxy URL.")
    @click.option("--timeout", type=int, help_section="Network", help="Timeout.")
    @click.option("--color", help_section="Display", help="Color mode.")
    def cli(debug, proxy, timeout, color):
        pass

    @cli.command(help_section="Management Commands")
    def image():
        """Manage images."""

    @cli.command()
    def run():
        """Run a container."""

    @cli.command(help_section="Management Commands")
    def network():
        """Manage networks."""

    @cli.command(hidden=True, help_section="Secret")
    def dump():
        """Dump state."""

    return cli


def test_docker_example_default_layout_and_info_dict():
    cli = _docker_cli()
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert result.output == (
        "Usage: cli [OPTIONS] COMMAND [ARGS]...\n"
        "\n"
        "Options:\n"
        "  --debug  Enable debug.\n"
        "  --help   Show this message and exit.\n"
        "\n"
        "Network:\n"
        "  --proxy TEXT       Proxy URL.\n"
        "  --timeout INTEGER  Timeout.\n"
        "\n"
        "Display:\n"
        "  --color TEXT  Color mode.\n"
        "\n"
        "Commands:\n"
        "  run  Run a container.\n"
        "\n"
        "Management Commands:\n"
        "  image    Manage images.\n"
        "  network  Manage networks.\n"
    )
    assert "Secret" not in result.output

    sub = runner.invoke(cli, ["image", "--help"])
    assert sub.output == (
        "Usage: cli image [OPTIONS]\n\n  Manage images.\n\n"
        "Options:\n  --help  Show this message and exit.\n"
    )

    ctx = _ctx(cli)
    info = cli.to_info_dict(ctx)
    assert info["command_sections"] == [
        {"name": "Commands", "commands": ["run"]},
        {"name": "Management Commands", "commands": ["image", "network"]},
    ]
    assert info["option_sections"] == [
        {"name": "Options", "params": ["debug", "_click_default_help"]},
        {"name": "Network", "params": ["proxy", "timeout"]},
        {"name": "Display", "params": ["color"]},
    ]
    assert "help_section" not in info
    assert info["commands"]["image"]["help_section"] == "Management Commands"
    assert "help_section" not in info["commands"]["run"]
    assert "dump" in info["commands"]
    params = {p["name"]: p for p in info["params"]}
    assert params["proxy"]["help_section"] == "Network"
    assert "help_section" not in params["debug"]
    assert "help_section" not in params["_click_default_help"]
    assert "help_section" not in click.Argument(["x"]).to_info_dict()
    assert cli.get_help_option(ctx).help_section is None


def test_docker_example_order_and_help_option_section():
    cli = _docker_cli(help_section_order=["Display"], help_option_section="Display")
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.output == (
        "Usage: cli [OPTIONS] COMMAND [ARGS]...\n"
        "\n"
        "Options:\n"
        "  --debug  Enable debug.\n"
        "\n"
        "Display:\n"
        "  --color TEXT  Color mode.\n"
        "  --help        Show this message and exit.\n"
        "\n"
        "Network:\n"
        "  --proxy TEXT       Proxy URL.\n"
        "  --timeout INTEGER  Timeout.\n"
        "\n"
        "Commands:\n"
        "  run  Run a container.\n"
        "\n"
        "Management Commands:\n"
        "  image    Manage images.\n"
        "  network  Manage networks.\n"
    )
    sub = runner.invoke(cli, ["image", "--help"])
    assert sub.output == (
        "Usage: cli image [OPTIONS]\n\n  Manage images.\n\n"
        "Display:\n  --help  Show this message and exit.\n"
    )
    ctx = _ctx(cli)
    info = cli.to_info_dict(ctx)
    assert info["option_sections"] == [
        {"name": "Options", "params": ["debug"]},
        {"name": "Display", "params": ["color", "_click_default_help"]},
        {"name": "Network", "params": ["proxy", "timeout"]},
    ]
    help_opt = cli.get_help_option(ctx)
    assert help_opt.help_section is None
    assert "help_section" not in help_opt.to_info_dict()

    plain_ctx = click.Context(cli, info_name="cli", **W)
    out = cli.get_help(plain_ctx)
    assert "Options:\n  --debug  Enable debug.\n  --help   Show this message and exit." in out
    assert cli.to_info_dict(plain_ctx)["option_sections"][0] == {
        "name": "Options",
        "params": ["debug", "_click_default_help"],
    }
    assert cli.get_help_option(plain_ctx).help_section is None


def _compat_cli(new):
    opt_kw = {"help_section": ""} if new else {}
    cmd_kw = {"help_section": "  "} if new else {}
    grp_kw = {"help_section": None} if new else {}
    settings = dict(W)
    if new:
        settings.update(help_section_order=["X"], hidden_help_sections=["Y"])

    @click.group(context_settings=settings, **grp_kw)
    @click.argument("src", required=False)
    @click.option("--debug", is_flag=True, help="Enable debug.", **opt_kw)
    def cli(src, debug):
        pass

    @cli.command(**cmd_kw)
    def run():
        """Run a container."""

    return cli


def test_unused_feature_keeps_output_unchanged():
    old, new = _compat_cli(False), _compat_cli(True)
    runner = CliRunner()
    old_out = runner.invoke(old, ["--help"]).output
    new_out = runner.invoke(new, ["--help"]).output
    assert new_out == old_out
    assert new_out.endswith(
        "Options:\n"
        "  --debug  Enable debug.\n"
        "  --help   Show this message and exit.\n"
        "\n"
        "Commands:\n"
        "  run  Run a container.\n"
    )
    old_ctx, new_ctx = _ctx(old), _ctx(new)
    new_info = new.to_info_dict(new_ctx)
    assert new_info == old.to_info_dict(old_ctx)
    assert "command_sections" not in new_info
    assert "option_sections" not in new_info
    assert "help_section" not in new_info
    assert set(new_ctx.to_info_dict()) == set(old_ctx.to_info_dict())


def test_translation_lookup_each_call(monkeypatch):
    import click.core

    original = click.core._

    @click.group()
    @click.option("--a", help_section="Optionen", help="A.")
    @click.option("--b", help_section="Options", help="B.")
    def cli(a, b):
        pass

    @cli.command(help_section="Befehle")
    def x():
        """X."""

    @cli.command(help_section="Commands")
    def y():
        """Y."""

    def fake(message):
        return {"Options": "Optionen", "Commands": "Befehle"}.get(message, message)

    monkeypatch.setattr(click.core, "_", fake)
    ctx = click.Context(cli, info_name="cli", **W)
    assert cli.get_help(ctx) == (
        "Usage: cli [OPTIONS] COMMAND [ARGS]...\n"
        "\n"
        "Optionen:\n"
        "  --a TEXT  A.\n"
        "  --help    Show this message and exit.\n"
        "\n"
        "Options:\n"
        "  --b TEXT  B.\n"
        "\n"
        "Befehle:\n"
        "  x  X.\n"
        "\n"
        "Commands:\n"
        "  y  Y."
    )
    info = cli.to_info_dict(ctx)
    assert info["option_sections"] == [
        {"name": "Optionen", "params": ["a", "_click_default_help"]},
        {"name": "Options", "params": ["b"]},
    ]
    assert info["command_sections"] == [
        {"name": "Befehle", "commands": ["x"]},
        {"name": "Commands", "commands": ["y"]},
    ]

    monkeypatch.setattr(click.core, "_", original)
    assert cli.get_help(ctx) == (
        "Usage: cli [OPTIONS] COMMAND [ARGS]...\n"
        "\n"
        "Options:\n"
        "  --b TEXT  B.\n"
        "  --help    Show this message and exit.\n"
        "\n"
        "Optionen:\n"
        "  --a TEXT  A.\n"
        "\n"
        "Commands:\n"
        "  y  Y.\n"
        "\n"
        "Befehle:\n"
        "  x  X."
    )
    info = cli.to_info_dict(ctx)
    assert info["option_sections"][0]["name"] == "Options"
    assert info["command_sections"][0] == {"name": "Commands", "commands": ["y"]}


def _layout_cli(sectioned):
    kw = {"help_section": "Shared"} if sectioned else {}

    @click.group(context_settings=W)
    @click.argument("src")
    @click.option("--a", help="A.")
    @click.option("--longer-option", help="L.", **kw)
    def cli(src, a, longer_option):
        pass

    @cli.command(**kw)
    def run():
        """Run."""

    @cli.command()
    def build():
        """Build."""

    return cli


def test_layout_positional_and_per_section_columns():
    runner = CliRunner()
    base = runner.invoke(_layout_cli(False), ["--help"]).output
    new = runner.invoke(_layout_cli(True), ["--help"]).output
    assert "Usage: cli [OPTIONS] SRC COMMAND [ARGS]..." in new
    i_base, i_new = base.index("Options:"), new.index("Options:")
    assert new[:i_new] == base[:i_base]
    assert new[i_new:] == (
        "Options:\n"
        "  --a TEXT  A.\n"
        "  --help    Show this message and exit.\n"
        "\n"
        "Shared:\n"
        "  --longer-option TEXT  L.\n"
        "\n"
        "Commands:\n"
        "  build  Build.\n"
        "\n"
        "Shared:\n"
        "  run  Run.\n"
    )


class _MySeq(collections.abc.Sequence):
    def __getitem__(self, i):
        return ["A"][i]

    def __len__(self):
        return 1


def test_list_settings_validation_and_inheritance():
    cmd = click.Command("c")
    for key in ("help_section_order", "hidden_help_sections"):
        q = f"'{key}'"
        cases = [
            ("x", TypeError, f"{q} must be a list or tuple of strings, got str."),
            ({"A"}, TypeError, f"{q} must be a list or tuple of strings, got set."),
            (range(2), TypeError, f"{q} must be a list or tuple of strings, got range."),
            (_MySeq(), TypeError, f"{q} must be a list or tuple of strings, got _MySeq."),
            (["A", 1, " "], TypeError, f"{q} must contain only strings, got int."),
            (["A", " ", 1], ValueError, f"{q} must not contain blank section names."),
            (
                ["Network", "B", "Network"],
                ValueError,
                f"{q} contains duplicate section name 'Network'.",
            ),
            (["*", "A", "*"], ValueError, f"{q} contains duplicate section name '*'."),
        ]
        for value, exc, msg in cases:
            _raises(exc, msg, click.Context, cmd, **{key: value})

        assert getattr(click.Context(cmd), key) is None
        ctx = click.Context(cmd, **{key: ["B", "A"]})
        assert getattr(ctx, key) == ("B", "A")
        assert isinstance(getattr(ctx, key), tuple)

        class L(list):
            pass

        assert getattr(click.Context(cmd, **{key: L(["Z"])}), key) == ("Z",)
        assert getattr(click.Context(cmd, **{key: []}), key) == ()

        parent = click.Context(cmd, **{key: ("P",)})
        assert getattr(click.Context(cmd, parent=parent), key) == ("P",)
        assert getattr(click.Context(cmd, parent=parent, **{key: ()}), key) == ()


def test_help_option_section_and_validation_order():
    cmd = click.Command("c")
    _raises(
        TypeError,
        "'help_option_section' must be a string or None, got int.",
        click.Context, cmd, help_option_section=1,
    )
    _raises(
        TypeError,
        "'help_option_section' must be a string or None, got bytes.",
        click.Context, cmd, help_option_section=b"x",
    )
    assert click.Context(cmd).help_option_section is None
    assert click.Context(cmd, help_option_section="  ").help_option_section is None
    assert click.Context(cmd, help_option_section=" Meta").help_option_section == " Meta"
    parent = click.Context(cmd, help_option_section="Meta")
    assert click.Context(cmd, parent=parent, help_option_section="").help_option_section == "Meta"
    assert click.Context(cmd, parent=parent).help_option_section == "Meta"
    assert (
        click.Context(cmd, parent=parent, help_option_section="Options").help_option_section
        == "Options"
    )

    _raises(
        TypeError,
        "'help_section_order' must be a list or tuple of strings, got str.",
        click.Context, cmd, help_section_order="x", help_option_section=1,
    )
    _raises(
        TypeError,
        "'help_option_section' must be a string or None, got int.",
        click.Context, cmd, help_option_section=1, hidden_help_sections="x",
    )
    _raises(
        TypeError,
        "'hidden_help_sections' must be a list or tuple of strings, got str.",
        click.Context, cmd, hidden_help_sections="x", command_help_sections=[1],
    )
    _raises(
        ValueError,
        "'help_section_order' contains duplicate section name 'A'.",
        click.Context, cmd, help_section_order=["A", "A"], command_help_sections=1,
    )


def test_context_errors_raised_before_parsing():
    msg = "'help_section_order' must be a list or tuple of strings, got str."

    @click.group(context_settings={"help_section_order": "x"})
    @click.version_option("1.0", prog_name="cli")
    def cli():
        click.echo("callback ran")

    @cli.command()
    def run():
        pass

    runner = CliRunner()
    for args in (["--help"], [], ["--version"], ["--bogus"], ["run"]):
        result = runner.invoke(cli, args)
        assert isinstance(result.exception, TypeError), args
        assert str(result.exception) == msg
        assert result.exit_code == 1
        assert "Usage" not in result.output
        assert "callback ran" not in result.output

    _raises(
        TypeError,
        "'help_option_section' must be a string or None, got int.",
        click.Command("c").make_context, "c", ["--help"], help_option_section=3,
    )

    @click.group()
    def cli2():
        pass

    @cli2.command(context_settings={"hidden_help_sections": 5})
    def sub():
        pass

    ok = runner.invoke(cli2, ["--help"])
    assert ok.exit_code == 0
    bad = runner.invoke(cli2, ["sub"])
    assert isinstance(bad.exception, TypeError)
    assert str(bad.exception) == (
        "'hidden_help_sections' must be a list or tuple of strings, got int."
    )


RUN_HELP = "Run the container using every configured option and then report."
LONG = "a" * 30


def test_hidden_help_sections():
    from click.shell_completion import ShellComplete

    @click.group(context_settings={**W, "hidden_help_sections": ["Network", "Internal"]})
    @click.option("--debug", is_flag=True, help="Enable debug.")
    @click.option("--proxy", help_section="Network", help="Proxy URL.")
    def cli(debug, proxy):
        click.echo(f"proxy={proxy}")

    @cli.command()
    @click.option("--port", help_section="Network", help="Port.")
    def run(port):
        click.echo(f"port={port}")

    run.help = RUN_HELP

    @cli.command(LONG, help_section="Internal")
    def internal():
        """Internal."""
        click.echo("internal ran")

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.output == (
        "Usage: cli [OPTIONS] COMMAND [ARGS]...\n"
        "\n"
        "Options:\n"
        "  --debug  Enable debug.\n"
        "  --help   Show this message and exit.\n"
        "\n"
        "Commands:\n"
        f"  run  {RUN_HELP}\n"
    )
    r = runner.invoke(cli, ["--proxy", "x", "run", "--port", "9"])
    assert r.exit_code == 0 and r.output == "proxy=x\nport=9\n"
    r = runner.invoke(cli, [LONG])
    assert r.exit_code == 0 and "internal ran" in r.output
    sub_help = runner.invoke(cli, ["run", "--help"]).output
    assert "--port" not in sub_help and "Network" not in sub_help

    comp = ShellComplete(cli, {}, "cli", "_CLI_COMPLETE")
    assert LONG in [c.value for c in comp.get_completions([], "a")]

    ctx = _ctx(cli)
    info = cli.to_info_dict(ctx)
    assert "option_sections" not in info
    assert "command_sections" not in info
    assert LONG in info["commands"]
    assert "proxy" in [p["name"] for p in info["params"]]
    assert "option_sections" not in info["commands"]["run"]

    child = click.Context(run, info_name="run", parent=ctx, hidden_help_sections=())
    assert "Network:\n  --port TEXT  Port." in run.get_help(child)

    @click.command()
    @click.option("--a", help_section="*", help="A.")
    @click.option("--b", help_section="Display", help="B.")
    def star(a, b):
        pass

    out = star.get_help(click.Context(star, info_name="star", **W, hidden_help_sections=["*"]))
    assert "*:" not in out and "--a" not in out
    assert "Display:\n  --b TEXT  B." in out
    out = star.get_help(
        click.Context(star, info_name="star", **W, hidden_help_sections=["Options"])
    )
    assert "Options:\n  --help  Show this message and exit." in out


def test_star_placeholder_ordering():
    @click.group(
        context_settings={
            **W,
            "help_section_order": ["Management Commands", "*", "Plugins"],
            "command_help_sections": {"lint": "Plugins", "run": "Commands"},
        }
    )
    def cli():
        pass

    @cli.command(help_section="Build")
    def build():
        """Build an image."""

    @cli.command(help_section="Management Commands")
    def image():
        """Manage images."""

    @cli.command()
    def lint():
        """Lint files."""

    @cli.command(help_section="Advanced")
    def run():
        """Run a container."""

    @cli.command(help_section="Advanced")
    def zap():
        """Remove everything."""

    result = CliRunner().invoke(cli, ["--help"])
    assert result.output == (
        "Usage: cli [OPTIONS] COMMAND [ARGS]...\n"
        "\n"
        "Options:\n"
        "  --help  Show this message and exit.\n"
        "\n"
        "Commands:\n"
        "  run  Run a container.\n"
        "\n"
        "Management Commands:\n"
        "  image  Manage images.\n"
        "\n"
        "Build:\n"
        "  build  Build an image.\n"
        "\n"
        "Advanced:\n"
        "  zap  Remove everything.\n"
        "\n"
        "Plugins:\n"
        "  lint  Lint files.\n"
    )
    info = cli.to_info_dict(_ctx(cli))
    assert info["command_sections"] == [
        {"name": "Commands", "commands": ["run"]},
        {"name": "Management Commands", "commands": ["image"]},
        {"name": "Build", "commands": ["build"]},
        {"name": "Advanced", "commands": ["zap"]},
        {"name": "Plugins", "commands": ["lint"]},
    ]
    assert cli.commands["run"].help_section == "Advanced"
    assert info["commands"]["run"]["help_section"] == "Advanced"

    @click.command(add_help_option=False)
    @click.option("--a", help_section="A", help="a.")
    @click.option("--b", help_section="B", help="b.")
    @click.option("--s", help_section="*", help="s.")
    @click.option("--c", help_section="C", help="c.")
    @click.option("--d", help_section="D", help="d.")
    def opts(a, b, s, c, d):
        pass

    def sections(order):
        ctx = click.Context(opts, info_name="opts", **W, help_section_order=order)
        names = [s["name"] for s in opts.to_info_dict(ctx)["option_sections"]]
        out = opts.get_help(ctx)
        positions = [out.index(f"\n{n}:\n") for n in names]
        assert positions == sorted(positions)
        return names

    assert sections(("C", "*", "A")) == ["C", "B", "*", "D", "A"]
    assert sections(("*",)) == ["A", "B", "*", "C", "D"]
    assert sections(None) == ["A", "B", "*", "C", "D"]
    assert sections(["C", "Options", "Nope"]) == ["C", "A", "B", "*", "D"]


def test_command_help_sections():
    cmd = click.Command("c")
    q = "'command_help_sections'"
    cases = [
        (["a"], TypeError, f"{q} must be a mapping of command names to section names, got list."),
        ("x", TypeError, f"{q} must be a mapping of command names to section names, got str."),
        ({1: "A"}, TypeError, f"{q} keys must be strings, got int."),
        ({"a": 1}, TypeError, f"{q} values must be strings, got int."),
        ({"a": " "}, ValueError, f"{q} must not map 'a' to a blank section name."),
        ({"ok": "A", "a": "", 1: 2}, ValueError, f"{q} must not map 'a' to a blank section name."),
        ({"ok": "A", 2: ""}, TypeError, f"{q} keys must be strings, got int."),
    ]
    for value, exc, msg in cases:
        _raises(exc, msg, click.Context, cmd, command_help_sections=value)

    m = {"run": "X"}
    ctx = click.Context(cmd, command_help_sections=m)
    m["run"] = "Y"
    m["new"] = "Z"
    assert ctx.command_help_sections == {"run": "X"}
    assert type(ctx.command_help_sections) is dict
    proxy = click.Context(cmd, command_help_sections=types.MappingProxyType({"a": "B"}))
    assert type(proxy.command_help_sections) is dict
    assert proxy.command_help_sections == {"a": "B"}
    assert click.Context(cmd, command_help_sections={}).command_help_sections == {}
    assert click.Context(cmd).command_help_sections is None
    assert click.Context(cmd, parent=ctx).command_help_sections is None

    grp = click.Group("grp")
    grp.add_command(click.Command("orig", help="Orig cmd."), name="alias")
    out = grp.get_help(click.Context(grp, info_name="grp", **W, command_help_sections={"orig": "X"}))
    assert "X:" not in out and "Commands:\n  alias  Orig cmd." in out
    out = grp.get_help(click.Context(grp, info_name="grp", **W, command_help_sections={"alias": "X"}))
    assert "X:\n  alias  Orig cmd." in out and "Commands:" not in out
    out = grp.get_help(
        click.Context(
            grp, info_name="grp", **W,
            command_help_sections={"alias": "Secret"}, hidden_help_sections=["Secret"],
        )
    )
    assert "alias" not in out

    g2 = click.Group("g2", commands=[click.Command("m", help="M cmd.", help_section="Mgmt")])
    out = g2.get_help(click.Context(g2, info_name="g2", **W, command_help_sections={"m": "Commands"}))
    assert "Commands:\n  m  M cmd." in out and "Mgmt:" not in out
    assert g2.commands["m"].help_section == "Mgmt"

    @click.group(context_settings={**W, "command_help_sections": {"run": "Mapped", "sub": "Groups"}})
    def cli():
        pass

    @cli.group()
    def sub():
        pass

    @sub.command()
    def run():
        """Run."""

    runner = CliRunner()
    top = runner.invoke(cli, ["--help"]).output
    assert "Groups:\n  sub" in top and "Commands:" not in top
    nested = runner.invoke(cli, ["sub", "--help"]).output
    assert "Mapped" not in nested and "Commands:\n  run  Run." in nested
    info = cli.to_info_dict(_ctx(cli))
    assert info["command_sections"] == [{"name": "Groups", "commands": ["sub"]}]
    assert "command_sections" not in info["commands"]["sub"]
    assert "help_section" not in info["commands"]["sub"]
    assert cli.commands["sub"].help_section is None

    src = click.Group("src")
    src.add_command(click.Command("x", help="X cmd."))
    cc = click.CommandCollection("cc", sources=[src])
    out = cc.get_help(click.Context(cc, info_name="cc", **W, command_help_sections={"x": "Src"}))
    assert "Src:\n  x  X cmd." in out


def test_subcommand_help_section():
    grp = click.Group("grp", subcommand_help_section="Management")
    assert grp.subcommand_help_section == "Management"

    @grp.command()
    def image():
        pass

    @grp.command
    def bare():
        pass

    @grp.command(help_section=None)
    def run():
        pass

    @grp.command(help_section="")
    def empty():
        pass

    @grp.command(help_section="Other")
    def other():
        pass

    @grp.group
    def bgroup():
        pass

    @grp.group(subcommand_help_section="Inner")
    def sub():
        pass

    @sub.command()
    def leaf():
        pass

    assert image.help_section == "Management"
    assert bare.help_section == "Management"
    assert run.help_section is None
    assert empty.help_section is None
    assert other.help_section == "Other"
    assert bgroup.help_section == "Management"
    assert bgroup.subcommand_help_section is None
    assert sub.help_section == "Management"
    assert sub.subcommand_help_section == "Inner"
    assert leaf.help_section == "Inner"

    added = click.Command("added")
    grp.add_command(added)
    assert added.help_section is None
    g2 = click.Group("g2", commands=[click.Command("c1")], subcommand_help_section="M")
    assert g2.commands["c1"].help_section is None

    grp.subcommand_help_section = "Later"

    @grp.command()
    def later():
        pass

    assert later.help_section == "Later"
    assert image.help_section == "Management"

    assert click.Group("g", subcommand_help_section="  ").subcommand_help_section is None
    assert click.Group("g").subcommand_help_section is None
    assert click.CommandCollection("cc", subcommand_help_section="X").subcommand_help_section == "X"

    @click.group(subcommand_help_section="Deco")
    def deco():
        pass

    assert deco.subcommand_help_section == "Deco"

    msg = "'subcommand_help_section' must be a string or None, got int."
    _raises(TypeError, msg, click.Group, "g", subcommand_help_section=1)
    _raises(TypeError, msg, click.Group, "g", subcommand_help_section=1, help_section=2)
    _raises(
        TypeError, msg, click.Group, "g", subcommand_help_section=1, chain=True,
        params=[click.Argument(["x"], required=False)],
    )

    class Rejecting(click.Command):
        def __init__(self, *args, **kwargs):
            if "help_section" in kwargs:
                raise TypeError("Rejecting does not take help_section")
            super().__init__(*args, **kwargs)

    def fa():
        pass

    def fb():
        pass

    def fc():
        pass

    def fd():
        pass

    g3 = click.Group("g3", subcommand_help_section="M")
    dec = g3.command(cls=Rejecting)
    _raises(TypeError, "Rejecting does not take help_section", dec, fa)
    assert "fa" not in g3.commands
    g3.command_class = Rejecting
    _raises(TypeError, "Rejecting does not take help_section", g3.command, fb)
    _raises(TypeError, "Rejecting does not take help_section", g3.command(help_section=None), fc)
    assert not g3.commands
    g4 = click.Group("g4")
    g4.command_class = Rejecting
    assert isinstance(g4.command()(fd), Rejecting)

    class MyGroup(click.Group):
        group_class = type

    g5 = MyGroup("g5", subcommand_help_section="M")

    def child():
        pass

    made = g5.group()(child)
    assert isinstance(made, MyGroup)
    assert made.help_section == "M"
    assert made.subcommand_help_section is None

    @click.group(
        subcommand_help_section="Management Commands",
        context_settings={**W, "hidden_help_sections": ["Network"]},
    )
    @click.option("--debug", is_flag=True, help="Enable debug.")
    @click.option("--proxy", help_section="Network", help="Proxy URL.")
    def cli(debug, proxy):
        pass

    @cli.command()
    def image2():
        """Manage images."""

    @cli.command(help_section=None)
    def run2():
        """Run a container."""

    assert image2.help_section == "Management Commands"
    assert run2.help_section is None
    assert CliRunner().invoke(cli, ["--help"]).output == (
        "Usage: cli [OPTIONS] COMMAND [ARGS]...\n"
        "\n"
        "Options:\n"
        "  --debug  Enable debug.\n"
        "  --help   Show this message and exit.\n"
        "\n"
        "Commands:\n"
        "  run2  Run a container.\n"
        "\n"
        "Management Commands:\n"
        "  image2  Manage images.\n"
    )


def test_hook_overrides_control_all_paths():
    opt_calls, cmd_calls = [], []

    class G(click.Group):
        def list_commands(self, ctx):
            return ["ghost", *super().list_commands(ctx)]

        def get_option_help_section(self, ctx, param):
            opt_calls.append(param.name)
            if param.name == "_click_default_help":
                return "Meta"
            return None

        def get_command_help_section(self, ctx, cmd_name, cmd):
            cmd_calls.append(cmd_name)
            return {
                "build": "Build", "deploy": "Alpha", "run": "   ",
                LONG: "Danger", "secret": "Build",
            }.get(cmd_name)

    cli = G(
        "cli",
        params=[
            click.Argument(["src"]),
            click.Option(["--verbose"], is_flag=True, help="Verbose."),
            click.Option(["--h"], hidden=True),
        ],
    )
    for name, text in [("build", "Build it."), ("deploy", "Deploy it."), ("run", RUN_HELP), (LONG, "Long.")]:
        cli.add_command(click.Command(name, help=text))
    cli.add_command(click.Command("secret", help="S.", hidden=True))

    ctx = click.Context(
        cli, info_name="cli", **W, help_option_section="Options",
        help_section_order=["Alpha"], hidden_help_sections=["Danger"],
    )
    out = cli.get_help(ctx)
    assert out[out.index("\nOptions:\n") + 1:] == (
        "Options:\n"
        "  --verbose  Verbose.\n"
        "\n"
        "Meta:\n"
        "  --help  Show this message and exit.\n"
        "\n"
        "Commands:\n"
        f"  run  {RUN_HELP}\n"
        "\n"
        "Alpha:\n"
        "  deploy  Deploy it.\n"
        "\n"
        "Build:\n"
        "  build  Build it."
    )
    info = cli.to_info_dict(ctx)
    assert info["command_sections"] == [
        {"name": "Commands", "commands": ["run"]},
        {"name": "Alpha", "commands": ["deploy"]},
        {"name": "Build", "commands": ["build"]},
    ]
    assert info["option_sections"] == [
        {"name": "Options", "params": ["verbose"]},
        {"name": "Meta", "params": ["_click_default_help"]},
    ]
    assert cmd_calls and "ghost" not in cmd_calls and "secret" not in cmd_calls
    assert opt_calls and "src" not in opt_calls and "h" not in opt_calls
    assert cli.commands["build"].help_section is None
    assert cli.get_help_option(ctx).help_section is None


def test_default_option_hook_and_bad_hook_returns():
    class Weird(click.Parameter):
        param_type_name = "weird"

        def __init__(self):
            super().__init__(["weird"])
            self.help_section = "Weird"

        def _parse_decls(self, decls, expose_value):
            return "weird", [], []

        def add_to_parser(self, parser, ctx):
            pass

        def get_help_record(self, ctx):
            return ("--weird", "Weird param.")

    cmd = click.Command(
        "c",
        params=[
            Weird(),
            click.Option(["--usage-help"], is_flag=True, help="Custom help."),
            click.Option(["--a"], help="A.", help_section="X"),
        ],
    )
    out = cmd.get_help(click.Context(cmd, info_name="c", **W, help_option_section="Meta"))
    assert "Weird:" not in out
    opts_at, x_at, meta_at = out.index("\nOptions:\n"), out.index("\nX:\n"), out.index("\nMeta:\n")
    assert opts_at < out.index("  --weird") < x_at
    assert opts_at < out.index("  --usage-help") < x_at
    assert opts_at < x_at < meta_at
    assert out.endswith("Meta:\n  --help  Show this message and exit.")

    class BadOpt(click.Command):
        def get_option_help_section(self, ctx, param):
            return 1

    bad = BadOpt("bad", params=[click.Option(["--x"])])
    msg = "get_option_help_section() must return a string or None, got int."
    _raises(TypeError, msg, bad.get_help, click.Context(bad, info_name="bad"))
    _raises(TypeError, msg, bad.to_info_dict, click.Context(bad, info_name="bad"))

    class BadCmd(click.Group):
        def get_command_help_section(self, ctx, cmd_name, cmd):
            return b"x"

    bg = BadCmd("bg", commands=[click.Command("c")])
    msg = "get_command_help_section() must return a string or None, got bytes."
    _raises(TypeError, msg, bg.get_help, click.Context(bg, info_name="bg"))
    _raises(TypeError, msg, bg.to_info_dict, click.Context(bg, info_name="bg"))

    class BlankOpt(click.Command):
        def get_option_help_section(self, ctx, param):
            return "  "

    blank = BlankOpt("b", params=[click.Option(["--x"], help_section="X")])
    bctx = click.Context(blank, info_name="b", **W)
    assert "X:" not in blank.get_help(bctx)
    assert "option_sections" not in blank.to_info_dict(bctx)


def test_custom_only_options_and_hidden_items():
    @click.command(add_help_option=False)
    @click.option("--a", help_section="X", help="A.")
    def c(a):
        pass

    assert c.get_help(click.Context(c, info_name="c", **W)) == (
        "Usage: c [OPTIONS]\n\nX:\n  --a TEXT  A."
    )

    @click.command()
    @click.option("--a", help_section="X", help="A.")
    def d(a):
        pass

    assert d.get_help(click.Context(d, info_name="d", **W)) == (
        "Usage: d [OPTIONS]\n\nOptions:\n  --help  Show this message and exit.\n\n"
        "X:\n  --a TEXT  A."
    )
    assert d.get_help(click.Context(d, info_name="d", **W, help_option_section="Meta")) == (
        "Usage: d [OPTIONS]\n\nX:\n  --a TEXT  A.\n\n"
        "Meta:\n  --help  Show this message and exit."
    )
    assert d.get_help_option(click.Context(d)).help_section is None

    @click.command(add_help_option=False)
    @click.option("--h1", hidden=True, help_section="Z")
    @click.option("--y", help_section="Y", help="Y.")
    @click.option("--z", help_section="Z", help="Z.")
    @click.option("--g", hidden=True, help_section="Ghost")
    def e(h1, y, z, g):
        pass

    assert e.get_help(click.Context(e, info_name="e", **W)) == (
        "Usage: e [OPTIONS]\n\nY:\n  --y TEXT  Y.\n\nZ:\n  --z TEXT  Z."
    )

    plain = click.Command("p", params=[click.Option(["--v"])])
    pctx = click.Context(plain, info_name="p", help_option_section="Options")
    assert plain.to_info_dict(pctx)["option_sections"] == [
        {"name": "Options", "params": ["v", "_click_default_help"]}
    ]
    assert "option_sections" not in plain.to_info_dict(click.Context(plain, info_name="p"))
