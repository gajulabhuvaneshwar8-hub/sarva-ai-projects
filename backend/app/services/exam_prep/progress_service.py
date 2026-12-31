"""Study progress synchronization helpers backed by PostgreSQL."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exam_prep import ExamProgress, ExamQuestion


async def sync_unit_progress(
    db: AsyncSession,
    *,
    user_id: UUID,
    material_id: UUID,
    unit_number: int = 0,
    score_percent: float | None = None,
) -> ExamProgress:
    """Recompute unit-level question completion and best mock-test score in PostgreSQL."""
    filters = [
        ExamQuestion.user_id == user_id,
        ExamQuestion.material_id == material_id,
    ]
    if unit_number > 0:
        filters.append(ExamQuestion.unit_number == unit_number)

    total_res = await db.execute(select(func.count(ExamQuestion.id)).where(*filters))
    total_q = int(total_res.scalar() or 0)

    comp_res = await db.execute(
        select(func.count(ExamQuestion.id)).where(*filters, ExamQuestion.is_completed.is_(True))
    )
    comp_q = int(comp_res.scalar() or 0)

    prog_res = await db.execute(
        select(ExamProgress).where(
            ExamProgress.user_id == user_id,
            ExamProgress.material_id == material_id,
            ExamProgress.unit_number == unit_number,
        )
    )
    prog = prog_res.scalar_one_or_none()
    now = datetime.now(timezone.utc)

    if prog is None:
        prog = ExamProgress(
            user_id=user_id,
            material_id=material_id,
            unit_number=unit_number,
            questions_total=total_q,
            questions_completed=comp_q,
            attempts_count=1 if score_percent is not None else 0,
            best_score_percent=round(score_percent, 2) if score_percent is not None else None,
            last_studied_at=now,
        )
        db.add(prog)
    else:
        prog.questions_total = total_q
        prog.questions_completed = comp_q
        if score_percent is not None:
            prog.attempts_count += 1
            rounded = round(score_percent, 2)
            prog.best_score_percent = (
                max(prog.best_score_percent, rounded)
                if prog.best_score_percent is not None
                else rounded
            )
        prog.last_studied_at = now
        prog.updated_at = now

    await db.commit()
    await db.refresh(prog)
    return prog
