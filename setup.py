"""Compile the decision modules and native replay kernels into a platform wheel."""
import os

from Cython.Build import cythonize
from setuptools import Extension, setup

flags = ["/O2", "/fp:strict"] if os.name == "nt" else ["-O3", "-ffp-contract=off"]
modules = ("accelerator_pool", "demand_forecast", "pressure_policy", "reactive_balancer",
           "latency_pool", "prefix_cache", "queue_replay_example")
extensions = [Extension(name, [name + ".py"], language="c++", extra_compile_args=flags)
              for name in modules]
extensions.append(Extension("_fleet_kernels", ["native/kernels.pyx"], include_dirs=["native"],
                            depends=["native/fleet.hpp"], language="c++", extra_compile_args=flags))
setup(ext_modules=cythonize(extensions, build_dir="build/cython",
                            compiler_directives={"language_level": 3, "annotation_typing": False,
                                                 "infer_types": False}))
