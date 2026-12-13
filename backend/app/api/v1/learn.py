"""Learn API (Phase 14): lessons, the lessons for each page, and each user's progress."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

from app.core import settings_store
from app.core.errors import AppError
from app.core.security import DB, CurrentUser
from app.learn import catalog as cat

router = APIRouter(tags=["learn"])


class NotFound(AppError):
    status, code = 404, "not_found"


def _progress(db, user) -> dict:
    v = settings_store.get_value(db, cat.SCOPE, cat.KEY, {}, user_id=user.id)
    return v if isinstance(v, dict) else {}


@router.get("/learn")
def overview(user: CurrentUser, db: DB):
    return cat.overview(_progress(db, user))


@router.get("/learn/lessons/{lesson_id}")
def lesson(lesson_id: str, user: CurrentUser, db: DB):
    out = cat.lesson(lesson_id, _progress(db, user))
    if out is None:
        raise NotFound(f"No lesson {lesson_id!r}.")
    return out


class ProgressIn(BaseModel):
    done: bool = True
    quiz: list[int] | None = Field(None, min_length=2, max_length=2, description="[right, total]")

    @model_validator(mode="after")
    def _check(self):
        if self.quiz is not None and not (0 <= self.quiz[0] <= self.quiz[1] <= 20):
            raise ValueError("quiz is [right, total] with 0 <= right <= total <= 20")
        return self


@router.put("/learn/lessons/{lesson_id}/progress")
def progress(lesson_id: str, body: ProgressIn, user: CurrentUser, db: DB):
    if lesson_id not in cat.catalog()["lessons"]:
        raise NotFound(f"No lesson {lesson_id!r}.")
    p = cat.mark(_progress(db, user), lesson_id, body.done, body.quiz)
    settings_store.set_value(db, cat.SCOPE, cat.KEY, p, user_id=user.id)
    return cat.overview(p)["progress"] | {"id": lesson_id, "done": body.done}
