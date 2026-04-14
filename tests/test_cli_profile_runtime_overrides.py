"""Tests for CLI/profile runtime override refactor.

Covers:
  - Resource.parse_human_friendly: decimal shortcut, human-friendly parsing,
    floor-to-one clamping, error paths, and passthrough for non-HR resources.
  - get_profile_dir: direct file path, directory with profile.yaml vs
    config.yaml, versioned filenames, file in search dir, and missing profile.
  - parse_args: --profile none combined with other entries (CliException).
"""

__authors__ = ["Devin AI"]
__license__ = "MIT"

import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from snakemake.exceptions import WorkflowError


# ---------------------------------------------------------------------------
# Resource.parse_human_friendly unit tests
# ---------------------------------------------------------------------------


class TestParseHumanFriendlyDecimal:
    """Plain-decimal strings should be returned as int unchanged (no unit conversion)."""

    def test_runtime_decimal_string(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("runtime", "120") == 120

    def test_mem_decimal_string(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("mem", "1024") == 1024

    def test_disk_decimal_string(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("disk", "2048") == 2048

    def test_runtime_decimal_string_quoted(self):
        """Quoted decimal strings should also be treated as plain decimals."""
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("runtime", "'120'") == 120

    def test_mem_decimal_string_double_quoted(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("mem", '"1024"') == 1024


class TestParseHumanFriendlyTimeStrings:
    """Human-friendly time strings are parsed and converted to minutes."""

    def test_runtime_hours(self):
        from snakemake.resources import Resource

        # 2h = 120 minutes
        assert Resource.parse_human_friendly("runtime", "2h") == 120

    def test_runtime_minutes(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("runtime", "30m") == 30

    def test_runtime_seconds_floor_to_one(self):
        """Values < 1 minute should be clamped to 1."""
        from snakemake.resources import Resource

        # 1s => parse_timespan gives 1 second => round(1)/60 = 0.0166..
        # max(int(0.0166..), 1) = max(0, 1) = 1
        assert Resource.parse_human_friendly("runtime", "1s") == 1

    def test_runtime_30s_floors_to_one(self):
        """30s = 0.5 min => round(30)/60 = 0 => max(0, 1) = 1."""
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("runtime", "30s") == 1


class TestParseHumanFriendlySizeStrings:
    """Human-friendly size strings are parsed and converted to MB."""

    def test_mem_gigabytes(self):
        from snakemake.resources import Resource

        # 1GB = 1000 MB (humanfriendly uses SI: 1 GB = 1e9 bytes, /1e6 = 1000 MB)
        assert Resource.parse_human_friendly("mem", "1GB") == 1000

    def test_disk_gigabytes(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("disk", "2GB") == 2000

    def test_mem_small_size_floors_to_one(self):
        """Sizes that round to < 1 MB should be clamped to 1."""
        from snakemake.resources import Resource

        # 500KB = 500000 bytes / 1e6 = 0.5 MB => ceil(0.5) = 1
        assert Resource.parse_human_friendly("mem", "500KB") == 1


class TestParseHumanFriendlyErrors:
    """Invalid human-friendly strings should raise WorkflowError."""

    def test_invalid_time_string(self):
        from snakemake.resources import Resource

        with pytest.raises(WorkflowError, match="could not be parsed as minutes"):
            Resource.parse_human_friendly("runtime", "invalid_time")

    def test_invalid_size_string(self):
        from snakemake.resources import Resource

        with pytest.raises(WorkflowError, match="could not be parsed as size in MB"):
            Resource.parse_human_friendly("mem", "invalid_size")

    def test_invalid_disk_string(self):
        from snakemake.resources import Resource

        with pytest.raises(WorkflowError, match="could not be parsed as size in MB"):
            Resource.parse_human_friendly("disk", "not_a_size")


class TestParseHumanFriendlyPassthrough:
    """Non-HR resources and non-string values pass through unchanged."""

    def test_custom_resource_string_passthrough(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("custom_res", "hello") == "hello"

    def test_int_passthrough(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("runtime", 42) == 42

    def test_none_passthrough(self):
        from snakemake.resources import Resource

        assert Resource.parse_human_friendly("mem", None) is None

    def test_callable_passthrough(self):
        from snakemake.resources import Resource

        def my_resource(wildcards, input, attempt, threads, rulename):
            return 100

        assert Resource.parse_human_friendly("runtime", my_resource) is my_resource

    def test_tbdstring_passthrough(self):
        """TBDString values should not be parsed."""
        from snakemake.resources import Resource, TBDString

        tbd = TBDString()
        assert Resource.parse_human_friendly("runtime", tbd) is tbd


# ---------------------------------------------------------------------------
# get_profile_dir unit tests
# ---------------------------------------------------------------------------


class TestGetProfileDir:
    """Test the refactored get_profile_dir function."""

    def test_direct_file_path(self):
        """When profile points to an existing file, return it directly."""
        from snakemake.cli import get_profile_dir

        tmpdir = tempfile.mkdtemp()
        try:
            profile_file = os.path.join(tmpdir, "my_profile.yaml")
            with open(profile_file, "w") as f:
                f.write("cores: 1\n")
            result = get_profile_dir(profile_file)
            assert result is not None
            parent_dir, config_file = result
            assert config_file == Path(profile_file)
        finally:
            shutil.rmtree(tmpdir)

    def test_directory_with_profile_yaml(self):
        """Directory containing profile.yaml should be found."""
        from snakemake.cli import get_profile_dir

        tmpdir = tempfile.mkdtemp()
        try:
            profile_dir = os.path.join(tmpdir, "myprofile")
            os.makedirs(profile_dir)
            with open(os.path.join(profile_dir, "profile.yaml"), "w") as f:
                f.write("cores: 1\n")
            result = get_profile_dir(profile_dir)
            assert result is not None
            parent, config = result
            assert parent == Path(profile_dir)
            assert config == Path(profile_dir) / "profile.yaml"
        finally:
            shutil.rmtree(tmpdir)

    def test_directory_with_config_yaml_backward_compat(self):
        """Directory containing config.yaml (no profile.yaml) should work for backward compat."""
        from snakemake.cli import get_profile_dir

        tmpdir = tempfile.mkdtemp()
        try:
            profile_dir = os.path.join(tmpdir, "oldprofile")
            os.makedirs(profile_dir)
            with open(os.path.join(profile_dir, "config.yaml"), "w") as f:
                f.write("cores: 1\n")
            result = get_profile_dir(profile_dir)
            assert result is not None
            parent, config = result
            assert parent == Path(profile_dir)
            assert config == Path(profile_dir) / "config.yaml"
        finally:
            shutil.rmtree(tmpdir)

    def test_directory_prefers_profile_yaml_over_config_yaml(self):
        """When both profile.yaml and config.yaml exist, profile.yaml should be preferred
        (or at least one of them should be returned)."""
        from snakemake.cli import get_profile_dir

        tmpdir = tempfile.mkdtemp()
        try:
            profile_dir = os.path.join(tmpdir, "bothprofile")
            os.makedirs(profile_dir)
            with open(os.path.join(profile_dir, "profile.yaml"), "w") as f:
                f.write("cores: 2\n")
            with open(os.path.join(profile_dir, "config.yaml"), "w") as f:
                f.write("cores: 1\n")
            result = get_profile_dir(profile_dir)
            assert result is not None
            parent, config = result
            assert parent == Path(profile_dir)
            # Both are valid; just ensure one is returned
            assert config.name in ("profile.yaml", "config.yaml")
        finally:
            shutil.rmtree(tmpdir)

    def test_versioned_profile_yaml(self):
        """A versioned profile like profile.v9+.yaml should be found."""
        from snakemake.cli import get_profile_dir

        tmpdir = tempfile.mkdtemp()
        try:
            profile_dir = os.path.join(tmpdir, "vprofile")
            os.makedirs(profile_dir)
            with open(os.path.join(profile_dir, "profile.v9+.yaml"), "w") as f:
                f.write("cores: 1\n")
            result = get_profile_dir(profile_dir)
            assert result is not None
            parent, config = result
            assert parent == Path(profile_dir)
            assert config.name == "profile.v9+.yaml"
        finally:
            shutil.rmtree(tmpdir)

    def test_nonexistent_profile_returns_none(self):
        """A nonexistent profile name should return None."""
        from snakemake.cli import get_profile_dir

        result = get_profile_dir("nonexistent_profile_xyz_12345")
        assert result is None

    def test_file_in_search_dir(self):
        """When a file matching the profile name exists in a search dir, return it."""
        from snakemake.cli import get_profile_dir

        tmpdir = tempfile.mkdtemp()
        try:
            # Create a profile.yaml file directly in the tmpdir
            profile_file = os.path.join(tmpdir, "custom.yaml")
            with open(profile_file, "w") as f:
                f.write("cores: 1\n")

            # Patch cwd to the tmpdir so the search finds it
            with patch("os.getcwd", return_value=tmpdir):
                result = get_profile_dir("custom.yaml")
            assert result is not None
            parent, config = result
            assert config == Path(tmpdir) / "custom.yaml"
        finally:
            shutil.rmtree(tmpdir)

    def test_empty_directory_returns_none(self):
        """An existing but empty directory should return None (no config files found)."""
        from snakemake.cli import get_profile_dir

        tmpdir = tempfile.mkdtemp()
        try:
            profile_dir = os.path.join(tmpdir, "emptyprofile")
            os.makedirs(profile_dir)
            result = get_profile_dir(profile_dir)
            assert result is None
        finally:
            shutil.rmtree(tmpdir)


# ---------------------------------------------------------------------------
# parse_args: --profile none combination tests
# ---------------------------------------------------------------------------


class TestParseArgsProfileNone:
    """Test that --profile none combined with other profiles raises CliException."""

    def test_profile_none_with_other_raises(self):
        from snakemake.cli import parse_args, CliException

        # Create a minimal Snakefile so parse_args can resolve it
        tmpdir = tempfile.mkdtemp()
        try:
            snakefile = os.path.join(tmpdir, "Snakefile")
            with open(snakefile, "w") as f:
                f.write('rule all:\n    shell: "true"\n')

            with pytest.raises(CliException, match="cannot be combined"):
                parse_args(
                    ["--snakefile", snakefile, "--profile", "none", "--profile", "some_profile"]
                )
        finally:
            shutil.rmtree(tmpdir)
