"""The synthetic sample passes the checks and the trial on the college the database holds."""

from pathlib import Path

from django.core.management import call_command

from apps.college.models import Program
from apps.identity.models import User
from apps.imports import services
from apps.imports.models import ImportBatch


def sample(tmp_path: Path, *flags: str) -> bytes:
    out = tmp_path / "sample.xlsx"
    call_command("import_sample", "--out", str(out), "--prefix", "T1", *flags)
    return out.read_bytes()


def upload(chief: User, content: bytes) -> ImportBatch:
    return services.upload(
        actor=chief, file_name="sample.xlsx", content=content, reference="عينة اصطناعية"
    )


def test_the_sample_is_clean_and_its_trial_refuses_nothing(
    chief: User, system: Program, tmp_path: Path
) -> None:
    batch = upload(chief, sample(tmp_path))
    assert batch.status == ImportBatch.Status.READY
    assert services.summary(batch).rows == {"students": 3, "charges": 6, "banks": 1, "cash": 1}
    tried = services.try_batch(actor=chief, batch_id=batch.pk)
    assert tried.status == ImportBatch.Status.TRIED


def test_the_broken_sample_has_one_program_to_correct(
    chief: User, system: Program, tmp_path: Path
) -> None:
    batch = upload(chief, sample(tmp_path, "--broken"))
    assert batch.status == ImportBatch.Status.PROBLEMS
    [line] = services.flagged(batch)
    assert (line.key, [problem["code"] for problem in line.problems]) == (
        "T1-001",
        ["PROGRAM_NOT_FOUND"],
    )
