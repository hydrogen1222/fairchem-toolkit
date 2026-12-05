"""Structure format and constraint regression tests (no model weights required)."""
from __future__ import annotations

import numpy as np
import pytest
from ase import Atoms
from ase.constraints import FixAtoms, FixCartesian, FixScaled
from ase.io import write

from mliport.gpumd.input import build_model_xyz
from mliport.structure_io import discover_structures, read_structure


@pytest.mark.parametrize("pbc", [False, True, [True, True, False]])
@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("suffix", [".xyz", ".extxyz", ".traj"])
def test_ase_structure_roundtrip(tmp_path, pbc, frozen, suffix):
    atoms = Atoms("Li2", positions=[[1, 1, 1], [2, 2, 2]], cell=[8, 9, 10], pbc=pbc)
    if frozen:
        atoms.set_constraint(FixAtoms(indices=[0]))
    path = tmp_path / ("structure" + suffix)
    write(path, atoms, format="traj" if suffix == ".traj" else "extxyz")
    loaded = read_structure(path)
    np.testing.assert_array_equal(loaded.pbc, atoms.pbc)
    np.testing.assert_allclose(loaded.positions, atoms.positions)
    np.testing.assert_allclose(loaded.cell, atoms.cell)
    assert bool(loaded.constraints) == frozen


@pytest.mark.parametrize("name", ["POSCAR", "CONTCAR", "POSCAR.slab", "slab.vasp", "slab.poscar", "slab.contcar"])
def test_poscar_selective_dynamics(tmp_path, name):
    atoms = Atoms("Li2", positions=[[1, 1, 1], [2, 2, 2]], cell=[8, 9, 10], pbc=True)
    atoms.set_constraint([FixAtoms(indices=[0]), FixScaled(1, mask=[True, False, True])])
    path = tmp_path / name
    write(path, atoms, format="vasp")
    loaded = read_structure(path)
    assert loaded.pbc.all()
    assert {type(c) for c in loaded.constraints} == {FixAtoms, FixScaled}


@pytest.mark.parametrize("dimension", [0, 1, 2, 3])
@pytest.mark.parametrize("frozen", [False, True])
def test_gaussian(tmp_path, dimension, frozen):
    path = tmp_path / "sample.gjf"
    tv = ["Tv 8 0 0", "Tv 0 9 0", "Tv 0 0 10"][:dimension]
    row = "Li -1 1 1 1" if frozen else "Li 1 1 1"
    path.write_text("#p opt\n\nTitle\n\n0 2\n" + row + "\n" + "\n".join(tv) + "\n\n")
    atoms = read_structure(path)
    assert sum(atoms.pbc) == dimension
    assert atoms.info["spin_multiplicity"] == 2
    assert bool(atoms.constraints) == frozen


@pytest.mark.parametrize("periodic", ["NONE", "X", "XY", "XYZ"])
@pytest.mark.parametrize("components", [None, "XYZ", "X", "YZ"])
def test_cp2k(tmp_path, periodic, components):
    path = tmp_path / "sample.inp"
    constraint = ""
    if components:
        constraint = f"""
&MOTION
  &CONSTRAINT
    &FIXED_ATOMS
      COMPONENTS_TO_FIX {components}
      LIST 1..1
    &END FIXED_ATOMS
  &END CONSTRAINT
&END MOTION
"""
    path.write_text(f"""
&FORCE_EVAL
  &SUBSYS
    &CELL
      ABC [angstrom] 8 9 10
      ALPHA_BETA_GAMMA 90 90 70
      PERIODIC {periodic}
    &END CELL
    &COORD
      SCALED
      custom 0.1 0.2 0.3
      Li 0.3 0.4 0.5
    &END COORD
    &KIND custom
      ELEMENT Li
    &END KIND
  &END SUBSYS
&END FORCE_EVAL
""" + constraint)
    atoms = read_structure(path)
    assert list(atoms.pbc) == [axis in periodic for axis in "XYZ"]
    np.testing.assert_allclose(atoms.get_scaled_positions(wrap=False)[0], [0.1, 0.2, 0.3])
    assert bool(atoms.constraints) == bool(components)
    if components:
        assert type(atoms.constraints[0]) is (FixAtoms if components == "XYZ" else FixScaled)


@pytest.mark.parametrize("entry,kind", [("", None), ("{ C 0 C }", FixAtoms), ("{ Y 0:1 C }", FixCartesian)])
def test_orca(tmp_path, entry, kind):
    path = tmp_path / "sample.inp"
    geom = "%geom\nConstraints\n" + entry + "\nend\nend\n" if entry else ""
    path.write_text("! B3LYP Opt\n" + geom + "* xyz -1 2\nLi 0 0 0\nH 0 0 1\n*\n")
    atoms = read_structure(path)
    assert not atoms.pbc.any()
    assert atoms.info["charge"] == -1
    assert atoms.info["spin_multiplicity"] == 2
    assert bool(atoms.constraints) == bool(entry)
    if kind:
        assert all(type(c) is kind for c in atoms.constraints)


@pytest.mark.parametrize("name,content", [
    ("paper.pdf", "not geometry"),
    ("bad.inp", "unrecognized"),
    ("bad.inp", "! Opt\n* xyzfile 0 1 molecule.xyz\n"),
    ("bad.inp", "@INCLUDE geometry.inc\n&FORCE_EVAL\n&END\n"),
    ("bad.gjf", "# opt=modredundant\n\nTitle\n\n0 1\nH 0 0 0\n"),
    ("bad.inp", "! Opt\n%geom\nConstraints\n{ B 0 1 C }\nend\nend\n* xyz 0 1\nH 0 0 0\nH 0 0 1\n*\n"),
])
def test_unsupported_is_explicit(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content)
    with pytest.raises(ValueError):
        read_structure(path)


def test_native_gpumd_cannot_drop_constraints(tmp_path):
    atoms = Atoms("Li", positions=[[1, 1, 1]], cell=[8, 8, 8], pbc=True)
    atoms.set_constraint(FixAtoms(indices=[0]))
    with pytest.raises(ValueError, match="constraints"):
        build_model_xyz(atoms, tmp_path / "model.xyz")
    assert not (tmp_path / "model.xyz").exists()


def test_discovery(tmp_path):
    names = ["POSCAR.slab", "molecule.gjf", "sample.inp", "slab.extxyz", "paper.pdf", "INCAR"]
    for name in names:
        (tmp_path / name).touch()
    assert {path.name for path in discover_structures(tmp_path)} == set(names[:4])


def test_orca_star_xyz_without_space(tmp_path):
    path = tmp_path / "sample.inp"
    path.write_text("! PBE\n%pal nprocs 4 end\n*xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
    assert len(read_structure(path)) == 2


def test_orca_xyzfile_is_still_rejected(tmp_path):
    path = tmp_path / "sample.inp"
    path.write_text("! PBE\n*xyzfile 0 1 molecule.xyz\n")
    with pytest.raises(ValueError):
        read_structure(path)


def test_constraint_canonicalisation_is_exact_and_idempotent():
    from mliport.structure_io import canonical_constraints

    atoms = Atoms("Cu6", positions=np.arange(18.0).reshape(6, 3), cell=[9, 9, 9], pbc=True)
    atoms.set_constraint(
        [
            FixCartesian(0, mask=[True, True, True]),
            FixCartesian(1, mask=[True, True, False]),
            FixCartesian(2, mask=[True, True, False]),
            FixCartesian(3, mask=[False, False, False]),
            FixCartesian(4, mask=[True, False, False]),
            FixCartesian(4, mask=[False, True, False]),
            FixAtoms(indices=[5]),
        ]
    )
    rng = np.random.default_rng(0)
    moved, forces = rng.normal(size=(6, 3)), rng.normal(size=(6, 3))

    def effect(a):
        m, f = atoms.positions + moved, forces.copy()
        for c in a.constraints:
            c.adjust_positions(a, m)
            c.adjust_forces(a, f)
        return m, f

    before = effect(atoms)
    canonical_constraints(atoms)
    kinds = [(type(c), sorted(int(i) for i in c.get_indices())) for c in atoms.constraints]
    assert kinds == [(FixAtoms, [0, 5]), (FixCartesian, [1, 2, 4])]
    for got, want in zip(effect(atoms), before, strict=True):
        np.testing.assert_allclose(got, want, atol=1e-12)
    canonical_constraints(atoms)
    assert [(type(c), sorted(int(i) for i in c.get_indices())) for c in atoms.constraints] == kinds
