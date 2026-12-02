from pathlib import Path
from shutil import copytree

from setuptools import Distribution, setup
from setuptools.command.build_py import build_py
from wheel.bdist_wheel import bdist_wheel


class PlatformPackage(Distribution):
    def has_ext_modules(self):
        return True


class PlatformWheel(bdist_wheel):
    def get_tag(self):
        return "py3", "none", "linux_aarch64"


class BuildPython(build_py):
    def run(self):
        super().run()
        library = Path(__file__).resolve().parent / "lib"
        copytree(library, Path(self.build_lib) / "pandora_yolov5" / "lib", dirs_exist_ok=True)


setup(
    distclass=PlatformPackage,
    cmdclass={"build_py": BuildPython, "bdist_wheel": PlatformWheel},
)
