from app.database import db
import uuid
import enum
from datetime import datetime,timezone
from sqlalchemy.ext.associationproxy import association_proxy


# ---------------------------------------------------------------------------
# Enums — using real enums instead of free-text strings prevents typos like
# "medum" silently breaking XP/level lookups, and lets Postgres index/query
# them efficiently.
# ---------------------------------------------------------------------------

class RoleEnum(str, enum.Enum):
    learner = "learner"
    mentor = "mentor"
    admin = "admin"


class LanguageEnum(enum.Enum):
    GO = "go"
    PYTHON = "python"
    JAVASCRIPT = "javascript"
    TYPESCRIPT = "typescript"
    
class LevelEnum(str, enum.Enum):
    easy = "easy"
    medium = "medium"
    hard = "hard"
    expert = "expert"
    possible = "possible"


class ProgressStatusEnum(str, enum.Enum):
    picked = "picked"
    in_progress = "in_progress"
    submitted = "submitted"
    completed = "completed"


class SubmissionStatusEnum(str, enum.Enum):
    pending = "pending"       # queued, waiting for AI evaluation
    evaluating = "evaluating" # worker has picked it up
    completed = "completed"   # evaluation finished (passed or failed)
    failed = "failed"         # evaluator errored out (e.g. Groq call failed)


class MentorLearnerStatusEnum(str, enum.Enum):
    pending = "pending"
    active = "active"
    declined = "declined"
    ended = "ended"


class SuggestionStatusEnum(str, enum.Enum):
    suggested = "suggested"   # agent proposed it, gathering picks
    queued = "queued"         # pick_count hit the threshold (5), waiting on a mentor
    approved = "approved"     # mentor approved — a real Exercise now exists for it
    rejected = "rejected"     # mentor rejected it


# fixed threshold: once an ExerciseSuggestion reaches this many distinct
# learner picks, it flips to 'queued' and appears in the mentor approval
# queue. Kept as a constant here (not a DB column) so it can be bumped
# without a migration.
SUGGESTION_QUEUE_THRESHOLD = 5


class User(db.Model):

    __tablename__ = "user"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email = db.Column(db.String(200), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.Enum(RoleEnum), nullable=False, default=RoleEnum.learner)
    total_xp = db.Column(db.Integer, nullable=False, default=0)  # denormalized, updated on completion
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    suspended_at = db.Column(db.DateTime, nullable=True)  # set while an admin keeps them out
    playground_until = db.Column(db.DateTime, nullable=True)  # how long their playground subscription lasts
    session = db.Column(db.Integer, nullable=False, default=0)  # goes up with a new password, ending old sign-ins

    # relationships
    profile = db.relationship("Profile", back_populates="user", uselist=False)
    exercises_created = db.relationship("Exercise", back_populates="creator", lazy="dynamic")
    projects_created = db.relationship("Project", back_populates="creator", lazy="dynamic")
    submissions = db.relationship("Submit_Exercise", back_populates="user", lazy="dynamic")
    progress = db.relationship("ExerciseProgress", back_populates="user", lazy="dynamic")
    projects_picked = db.relationship("ProjectPick", back_populates="user", lazy="dynamic")
    project_submissions = db.relationship("ProjectSubmission", back_populates="user", lazy="dynamic")

    # mentor-side and learner-side of the MentorLearner relationship
    mentees = db.relationship("MentorLearner",foreign_keys="MentorLearner.mentor_id",back_populates="mentor",lazy="dynamic",)
    mentors = db.relationship("MentorLearner",foreign_keys="MentorLearner.learner_id",back_populates="learner",lazy="dynamic",)


class Admin(db.Model):
    """Someone who looks after Folio. Kept apart from learners and mentors: another table, another
    sign-in page, and no sign-up. Who may be one comes from ADMIN_EMAILS."""

    __tablename__ = "admin"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email = db.Column(db.String(200), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=True)   # empty until they follow the emailed link
    session = db.Column(db.Integer, nullable=False, default=0)  # goes up with a new password, ending old sign-ins
    link_hash = db.Column(db.String(64), nullable=True, unique=True)
    link_sent_at = db.Column(db.DateTime, nullable=True)


class PasswordReset(db.Model):
    """A link that was emailed to someone who forgot their password."""

    __tablename__ = "password_reset"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)


class LanguageReport(db.Model):
    """The monthly language report, so that each month's is emailed only once."""

    __tablename__ = "language_report"

    month = db.Column(db.String(7), primary_key=True)   # such as 2027-01
    started_at = db.Column(db.DateTime, nullable=False)
    sent_at = db.Column(db.DateTime, nullable=True)


class Profile(db.Model):
    """Single profile table for every user, regardless of role.

    Replaces the old ProfileCard/MentorCard split — role already lives on
    User, so there's no need for two near-identical tables. `expertise` is
    only meaningful for mentors and stays nullable for learners.
    """

    __tablename__ = "profile"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, unique=True, index=True)
    name = db.Column(db.String(200), nullable=False)
    bio = db.Column(db.String(500), nullable=True)
    expertise = db.Column(db.String(500), nullable=True)  # mentors only
    image_url = db.Column(db.String(500), nullable=True)  # points to S3/R2, not raw bytes
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    user = db.relationship("User", back_populates="profile")
    
        # mentor-side and learner-side of the MentorLearner relationship
    # menteesp = db.relationship("MentorLearner",foreign_keys="MentorLearner.mentor_id",back_populates="mentor",lazy="dynamic",)
    # mentorsp = db.relationship("MentorLearner",foreign_keys="MentorLearner.learner_id",back_populates="learner",lazy="dynamic",)

    def to_dict(self):
        """What everyone signed in may see, so there is no email address in it."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "bio": self.bio,
            "expertise": self.expertise,
            "role": self.user.role.value,
            "total_xp": self.user.total_xp,
            "image_url": self.image_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

# This model hold the data for the different exercise and some infomation about them
class Exercise(db.Model):
    __tablename__ = 'exercises'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)   # was String(500)
    level = db.Column(db.Enum(LevelEnum), nullable=False)
    xp_points = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    created_by = db.Column(db.String(36), db.ForeignKey('user.id'), index=True)
    
    # new: the parts that used to be merged into description
    category = db.Column(db.String(30), nullable=False, default="other")
    instructions = db.Column(db.Text, nullable=False, default="")
    evaluation_criteria = db.Column(db.Text, nullable=False, default="")   # for the AI evaluator; mentors only
    # new
    language = db.Column(db.Enum(LanguageEnum), nullable=False, default=LanguageEnum.GO)
    # "program": tests type input and compare what is printed.
    # "function": a test's stdin is a call, and expected_output is what it should return.
    test_mode = db.Column(db.String(10), nullable=False, default="program", server_default="program")
    starter_code = db.Column(db.Text, nullable=False, default="")

    creator = db.relationship('User', back_populates='exercises_created')
    progress = db.relationship("ExerciseProgress", back_populates="exercise", lazy="dynamic")
    submissions = db.relationship("Submit_Exercise", back_populates="exercise", lazy="dynamic")
    test_cases = db.relationship(
        "ExerciseTestCase",
        back_populates="exercise",
        cascade="all, delete-orphan",
        order_by="ExerciseTestCase.created_at",
    )

    def to_dict(self):
        """Safe for learners: only the visible example tests."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "level": self.level.value,
            "xp_points": self.xp_points,
            "category": self.category,
            "instructions": self.instructions,
            "language": self.language.value,
            "starter_code": self.starter_code,
            "test_mode": self.test_mode,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "examples": [t.to_dict() for t in self.test_cases if not t.is_hidden],
            "test_count": len(self.test_cases),
        }
 
    def to_mentor_dict(self):
        """Mentors also see every test, hidden ones included."""
        data = self.to_dict()
        data["evaluation_criteria"] = self.evaluation_criteria
        data["test_cases"] = [t.to_dict(for_mentor=True) for t in self.test_cases]
        return data


class ExerciseTestCase(db.Model):
    # Not named TestCase, so pytest and unittest never mistake it for a test.
    __tablename__ = 'exercise_test_cases'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    exercise_id = db.Column(db.String(36), db.ForeignKey('exercises.id'), nullable=False, index=True)
    stdin = db.Column(db.Text, nullable=False, default="")        # input fed to the program
    expected_output = db.Column(db.Text, nullable=False)
    is_hidden = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    exercise = db.relationship("Exercise", back_populates="test_cases")

    def to_dict(self, for_mentor=False):
        if self.is_hidden and not for_mentor:
            return {"id": self.id, "is_hidden": True}   # never leak hidden tests
        return {
            "id": self.id,
            "stdin": self.stdin,
            "expected_output": self.expected_output,
            "is_hidden": self.is_hidden,
        }

# tracks a user's interaction with an exercise (picked, in progress, etc.)
class ExerciseProgress(db.Model):
    """Tracks user's interaction with exercises (started, last accessed)"""

    __tablename__ = "exercise_progress"
    __table_args__ = (
        db.UniqueConstraint("exercise_id", "user_id", name="uq_exercise_progress_user"),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    exercise_id = db.Column(db.String(36), db.ForeignKey("exercises.id"), nullable=False, index=True)
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    status = db.Column(db.Enum(ProgressStatusEnum), nullable=False, default=ProgressStatusEnum.picked)
    accessed_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    user = db.relationship("User", back_populates="progress")
    exercise = db.relationship("Exercise", back_populates="progress")

    def to_dict(self):
        return {
            "id": self.id,
            "exercise_id": self.exercise_id,
            "user_id": self.user_id,
            "status": self.status.value,
            "accessed_at": self.accessed_at.isoformat() if self.accessed_at else None,
        }


# This model holds the data for bigger-scope projects (capstone-style work),
# distinct from single exercises.
class Project(db.Model):
    __tablename__ = "projects"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(1000), nullable=False)
    level = db.Column(db.Enum(LevelEnum), nullable=False)
    xp_points = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    created_by = db.Column(db.String(36), db.ForeignKey("user.id"), index=True)

    creator = db.relationship("User", back_populates="projects_created")
    picks = db.relationship("ProjectPick", back_populates="project", lazy="dynamic")
    submissions = db.relationship("ProjectSubmission", back_populates="project", lazy="dynamic")

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "level": self.level.value,
            "xp_points": self.xp_points,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


# tracks which projects a user has picked, and their progress on it
class ProjectPick(db.Model):
    __tablename__ = "project_pick"
    __table_args__ = (
        db.UniqueConstraint("project_id", "user_id", name="uq_project_pick_user"),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = db.Column(db.String(36), db.ForeignKey("projects.id"), nullable=False, index=True)
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    status = db.Column(db.Enum(ProgressStatusEnum), nullable=False, default=ProgressStatusEnum.picked)
    picked_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    completed_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", back_populates="projects_picked")
    project = db.relationship("Project", back_populates="picks")

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id,
            "user_id": self.user_id,
            "status": self.status.value,
            "picked_at": self.picked_at.isoformat() if self.picked_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


# tracks a mentor <-> learner relationship. A learner can request multiple
# mentors; a mentor must accept before it becomes active. Subscription/plan
# limits (e.g. "max active mentors") plug in later on top of this table
# without changing its shape — enforce those in a service layer, not here.
class MentorLearner(db.Model):
    __tablename__ = "mentor_learner"
    __table_args__ = (
        db.Index("ix_mentor_learner_mentor_status", "mentor_id", "status"),
        db.Index("ix_mentor_learner_learner_status", "learner_id", "status"),
        db.UniqueConstraint("mentor_id","learner_id",name="uq_mentor_learner_pair"),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    mentor_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    learner_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    status = db.Column(db.Enum(MentorLearnerStatusEnum), nullable=False, default=MentorLearnerStatusEnum.pending)
    requested_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    responded_at = db.Column(db.DateTime, nullable=True)
    ended_at = db.Column(db.DateTime, nullable=True)

    mentor = db.relationship("User", foreign_keys=[mentor_id], back_populates="mentees")
    learner = db.relationship("User", foreign_keys=[learner_id], back_populates="mentors")
    mentor_profile = association_proxy("mentor", "profile")
    learner_profile = association_proxy("learner", "profile")

    def to_dict(self):
        return {
            "id": self.id,
            "mentor_id": self.mentor_id,
            "mentor_name":( self.mentor_profile.name if self. mentor_profile else None),
            "learner_id": self.learner_id,
            "learner_name": self.learner_profile.name if self.learner_profile else None,
            "status": self.status.value,
            "requested_at": self.requested_at.isoformat() if self.requested_at else None,
            "responded_at": self.responded_at.isoformat() if self.responded_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
        }


# an agent-proposed exercise that doesn't exist as a real Exercise yet.
# Learners "pick" (upvote) it; once pick_count crosses SUGGESTION_QUEUE_THRESHOLD
# it queues for a mentor to approve or reject. Approval creates the actual
# Exercise row and links back via resulting_exercise_id.
class ExerciseSuggestion(db.Model):
    __tablename__ = "exercise_suggestion"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(500), nullable=False)
    level = db.Column(db.Enum(LevelEnum), nullable=False)
    pick_count = db.Column(db.Integer, nullable=False, default=0)  # denormalized, like User.total_xp
    status = db.Column(db.Enum(SuggestionStatusEnum), nullable=False, default=SuggestionStatusEnum.suggested)
    queued_at = db.Column(db.DateTime, nullable=True)
    reviewed_by = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    resulting_exercise_id = db.Column(db.String(36), db.ForeignKey("exercises.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    reviewer = db.relationship("User", foreign_keys=[reviewed_by])
    resulting_exercise = db.relationship("Exercise", foreign_keys=[resulting_exercise_id])
    picks = db.relationship("ExerciseSuggestionPick", back_populates="suggestion", lazy="dynamic")

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "level": self.level.value,
            "pick_count": self.pick_count,
            "status": self.status.value,
            "queued_at": self.queued_at.isoformat() if self.queued_at else None,
            "reviewed_by": self.reviewed_by,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "resulting_exercise_id": self.resulting_exercise_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


# one row per learner who picked a suggestion. The unique constraint makes
# pick_count reflect distinct learners, not repeated clicks from one person.
class ExerciseSuggestionPick(db.Model):
    __tablename__ = "exercise_suggestion_pick"
    __table_args__ = (
        db.UniqueConstraint("suggestion_id", "user_id", name="uq_suggestion_pick_user"),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    suggestion_id = db.Column(db.String(36), db.ForeignKey("exercise_suggestion.id"), nullable=False, index=True)
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    picked_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    suggestion = db.relationship("ExerciseSuggestion", back_populates="picks")
    user = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "suggestion_id": self.suggestion_id,
            "user_id": self.user_id,
            "picked_at": self.picked_at.isoformat() if self.picked_at else None,
        }



class SubmissionTypeEnum(str, enum.Enum):
    text = "text"
    file = "file"


class FileTypeEnum(str, enum.Enum):
    pdf = "pdf"
    docx = "docx"


class ProjectSubmission(db.Model):
    """Tracks actual project submissions and grading — mirrors
    Submit_Exercise, but a project can be submitted as typed text OR an
    uploaded file (pdf/docx).

    `extracted_text` is always populated at submission time regardless of
    `submission_type`: for text submissions it's just a copy of
    `text_content`; for file submissions it's the text pulled out of the
    pdf/docx at upload time (so a corrupt/unreadable file is caught
    immediately, not later when the async worker picks it up). The
    evaluator always reads `extracted_text` — it never needs to branch on
    submission_type — and attaches the learner's credentials (name,
    user_id) plus the project's requirements before calling Groq.
    """

    __tablename__ = "project_submission"
    __table_args__ = (
        db.Index(
            "uq_project_submission_user_completed",
            "user_id", "project_id",
            unique=True,
            sqlite_where=db.text("is_completed = 1"),
            postgresql_where=db.text("is_completed = true"),
        ),
        db.CheckConstraint(
            "(submission_type = 'text' AND text_content IS NOT NULL) OR "
            "(submission_type = 'file' AND file_url IS NOT NULL)",
            name="ck_project_submission_content_matches_type",
        ),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = db.Column(db.String(36), db.ForeignKey("projects.id"), nullable=False, index=True)
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)

    submission_type = db.Column(db.Enum(SubmissionTypeEnum), nullable=False)
    text_content = db.Column(db.Text, nullable=True)       # set when submission_type = text
    file_url = db.Column(db.String(500), nullable=True)    # S3/R2 URL, set when submission_type = file
    file_name = db.Column(db.String(255), nullable=True)   # original filename
    file_type = db.Column(db.Enum(FileTypeEnum), nullable=True)
    extracted_text = db.Column(db.Text, nullable=True)     # always populated — what the evaluator reads

    status = db.Column(db.Enum(SubmissionStatusEnum), nullable=False, default=SubmissionStatusEnum.pending)
    score = db.Column(db.Integer, nullable=True)
    feedback = db.Column(db.Text, nullable=True)
    submitted_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    completed_at = db.Column(db.DateTime, nullable=True)
    is_completed = db.Column(db.Boolean, default=False, nullable=False)

    user = db.relationship("User", back_populates="project_submissions")
    project = db.relationship("Project", back_populates="submissions")

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id,
            "user_id": self.user_id,
            "user_name": (self.user.profile.name if self.user and self.user.profile else None),
            "project_title": self.project.title,
            "submission_type": self.submission_type.value,
            "text_content": self.text_content,
            "file_url": self.file_url,
            "file_name": self.file_name,
            "file_type": self.file_type.value if self.file_type else None,
            "status": self.status.value,
            "score": self.score,
            "feedback": self.feedback,
            "submitted_at": self.submitted_at.isoformat() if self.submitted_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "is_completed": self.is_completed,
        }



class Submit_Exercise(db.Model):
    """Tracks actual submissions and grading.
 
    `status` drives the evaluation flow: a submission is created as `pending`,
    flips to `evaluating` while it is graded, then `completed` or `failed`.
    `is_completed` stays as a fast boolean flag meaning "passed", since the
    unique constraint and XP awarding key off of it.
 
    For code exercises, `test_results` holds one entry per test case:
        {"test_id", "passed", "is_hidden", "actual_output", "stderr",
         "exit_code", "timed_out", "duration_ms"}
    """
 
    __tablename__ = "submit_exercise"
    __table_args__ = (
        # a user can only have ONE passed submission per exercise, enforced at
        # the DB level so concurrent requests can't both sneak through.
        db.Index(
            "uq_submit_exercise_user_completed",
            "user_id", "exercise_id",
            unique=True,
            sqlite_where=db.text("is_completed = 1"),
            postgresql_where=db.text("is_completed = true"),
        ),
    )
 
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    exercise_id = db.Column(db.String(36), db.ForeignKey("exercises.id"), nullable=False, index=True)
    answer = db.Column(db.Text, nullable=False)              # was String(500): code needs more room
    status = db.Column(db.Enum(SubmissionStatusEnum), nullable=False, default=SubmissionStatusEnum.pending)
    score = db.Column(db.Integer, nullable=True)
    feedback = db.Column(db.Text, nullable=True)
    test_results = db.Column(db.JSON, nullable=True)         # new: per-test results for code exercises
    reviewed_at = db.Column(db.DateTime, nullable=True)      # new: set when the exercise's mentor marks it reviewed
    mentor_comment = db.Column(db.Text, nullable=True)       # new: the mentor's note to the learner
    submitted_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    completed_at = db.Column(db.DateTime, nullable=True)
    is_completed = db.Column(db.Boolean, default=False, nullable=False)
 
    user = db.relationship("User", back_populates="submissions")
    exercise = db.relationship("Exercise", back_populates="submissions")
 
    def _learner_results(self):
        """Hidden tests show only pass or fail, so nothing about them leaks."""
        if self.test_results is None:
            return None
        out = []
        for r in self.test_results:
            if r.get("is_hidden"):
                out.append({"test_id": r.get("test_id"), "is_hidden": True, "passed": r.get("passed")})
            else:
                out.append(r)
        return out
 
    def to_dict(self):
        """Learner-safe."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "user_name": (self.user.profile.name if self.user and self.user.profile else None),
            "exercise_id": self.exercise_id,
            "exercise_name": self.exercise.title,
            "test_mode": self.exercise.test_mode,
            "answer": self.answer,
            "status": self.status.value,
            "score": self.score,
            "feedback": self.feedback,
            "test_results": self._learner_results(),
            "mentor_comment": self.mentor_comment,
            "reviewed_at": _iso_utc(self.reviewed_at),
            "submitted_at": _iso_utc(self.submitted_at),
            "complete_at": _iso_utc(self.completed_at),
            "is_completed": self.is_completed,
        }
 
    def to_summary_dict(self):
        """Light version for the mentor's list: no code, no per-test details."""
        results = self.test_results or []
        return {
            "id": self.id,
            "user_name": (self.user.profile.name if self.user and self.user.profile else None),
            "exercise_id": self.exercise_id,
            "exercise_name": self.exercise.title,
            "status": self.status.value,
            "score": self.score,
            "is_completed": self.is_completed,
            "passed_tests": sum(1 for r in results if r.get("passed")),
            "total_tests": len(results),
            "reviewed_at": _iso_utc(self.reviewed_at),
            "submitted_at": _iso_utc(self.submitted_at),
        }
 
    def to_my_summary_dict(self):
        """Light version for the learner's own list of reviewed code."""
        results = self.test_results or []
        creator = self.exercise.creator
        return {
            "id": self.id,
            "exercise_name": self.exercise.title,
            "mentor_name": (creator.profile.name if creator and creator.profile else None),
            "is_completed": self.is_completed,
            "score": self.score,
            "passed_tests": sum(1 for r in results if r.get("passed")),
            "total_tests": len(results),
            "reviewed_at": _iso_utc(self.reviewed_at),
            "submitted_at": _iso_utc(self.submitted_at),
        }
 
    def to_mentor_dict(self):
        """Mentors see every test result, hidden ones included."""
        data = self.to_dict()
        data["test_results"] = self.test_results
        return data
  
def _iso_utc(dt):
    """ISO string that always says 'UTC', so browsers show the right local time.
    (SQLite hands datetimes back without a timezone, which browsers read as local time.)"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()
 
 
class SubmissionMessage(db.Model):
    """One chat message between a learner and their mentor, about one submission."""
 
    __tablename__ = "submission_messages"
 
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    submission_id = db.Column(db.String(36), db.ForeignKey("submit_exercise.id"), nullable=False, index=True)
    sender_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True)
 
    sender = db.relationship("User")
 
    def to_dict(self, viewer_id):
        profile = self.sender.profile if self.sender else None
        return {
            "id": self.id,
            "sender_name": (profile.name if profile else None) or "Unknown",
            "is_mine": self.sender_id == viewer_id,
            "body": self.body,
            "created_at": _iso_utc(self.created_at),
        }


class BillingSettings(db.Model):
    """The one row of prices that admins set."""

    __tablename__ = "billing_settings"

    id = db.Column(db.Integer, primary_key=True)
    playground_price = db.Column(db.Integer, nullable=True)   # naira for 30 days; empty means free
    course_cut = db.Column(db.Integer, nullable=False, default=10)   # Folio's percentage of a course sale


class MentorPayout(db.Model):
    """Where a mentor's share of their sales goes. Paystack keeps the account number, not Folio."""

    __tablename__ = "mentor_payout"

    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), primary_key=True)
    subaccount = db.Column(db.String(60), nullable=False)
    bank_name = db.Column(db.String(200), nullable=False)
    account_name = db.Column(db.String(200), nullable=False)
    last_digits = db.Column(db.String(4), nullable=False)


class Course(db.Model):
    """Videos a mentor sells, or gives away when the price is 0."""

    __tablename__ = "course"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    mentor_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Integer, nullable=False)   # naira
    is_published = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    mentor = db.relationship("User")
    lessons = db.relationship("CourseLesson", back_populates="course", cascade="all, delete-orphan",
                              order_by="CourseLesson.created_at")


class CourseLesson(db.Model):
    """One video. The file itself is in the private courses bucket, under `video_key`."""

    __tablename__ = "course_lesson"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    course_id = db.Column(db.String(36), db.ForeignKey("course.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    video_key = db.Column(db.String(200), nullable=False)
    size = db.Column(db.BigInteger, nullable=False)   # bytes
    uploaded_at = db.Column(db.DateTime, nullable=True)   # empty until the whole video has arrived
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    course = db.relationship("Course", back_populates="lessons")


class Payment(db.Model):
    """Something a learner set out to pay for. It counts only once paid_at is set, which happens
    after Paystack itself has said that the money arrived. The id is Paystack's reference."""

    __tablename__ = "payment"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey("user.id"), nullable=False, index=True)
    course_id = db.Column(db.String(36), db.ForeignKey("course.id"), nullable=True, index=True)   # empty: playgrounds
    amount = db.Column(db.Integer, nullable=False)   # naira
    cut = db.Column(db.Integer, nullable=False)   # Folio's percentage at the time: 100 for playgrounds
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    paid_at = db.Column(db.DateTime, nullable=True, index=True)

    user = db.relationship("User")
    course = db.relationship("Course")
