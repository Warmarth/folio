# repositories/submit_exercise_repository.py
from app.models import Submit_Exercise,SubmissionStatusEnum
from app.database import db

class SubmitExerciseRepository:

    @staticmethod
    def get_completed(user_id, exercise_id):
        return Submit_Exercise.query.filter_by(user_id=user_id, exercise_id=exercise_id, is_completed=True).first()

    @staticmethod
    def get_ungraded(user_id, exercise_id):
        """An attempt that never got a result (still running, or the grader failed).
        Graded attempts are never returned: they are history, and must not be overwritten."""
        return Submit_Exercise.query.filter(
            Submit_Exercise.user_id == user_id,
            Submit_Exercise.exercise_id == exercise_id,
            Submit_Exercise.status != SubmissionStatusEnum.completed,
        ).order_by(Submit_Exercise.submitted_at.desc()).first()

    @staticmethod
    def create(user_id, exercise_id, answer):
        submission = Submit_Exercise(
            user_id=user_id,
            exercise_id=exercise_id,
            answer=answer,
            status=SubmissionStatusEnum.evaluating,
        )
        db.session.add(submission)
        return submission

    @staticmethod
    def save():
        db.session.commit()