from django.conf import settings
from django.urls import include, path

from rest_framework.routers import DefaultRouter, SimpleRouter
from rest_framework_nested import routers

from teleband.users.api.views import UserViewSet
from teleband.courses.api.views import EnrollmentViewSet, CourseViewSet
from teleband.assignments.api.views import (
    AssignmentViewSet,
    ActivityViewSet,
    PiecePlanViewSet,
)
from teleband.submissions.api.views import (
    GradeViewSet,
    SubmissionViewSet,
    AttachmentViewSet,
    TeacherSubmissionViewSet,
    ActivityProgressViewSet,
)
from teleband.musics.api.views import PieceViewSet, PieceDraftViewSet
from teleband.instruments.api.views import InstrumentViewSet
from teleband.users.api.views import UserInstrumentConfigViewSet
from teleband.studies.api.views import DueSurveyViewSet

if settings.DEBUG:
    router = DefaultRouter()
    nested_cls = routers.NestedDefaultRouter
else:
    router = SimpleRouter()
    nested_cls = routers.NestedSimpleRouter

router.register("users", UserViewSet)
router.register("enrollments", EnrollmentViewSet)
router.register("courses", CourseViewSet)
router.register("pieces", PieceViewSet)
router.register("piece-drafts", PieceDraftViewSet, basename="piece-draft")
router.register("piece-plans", PiecePlanViewSet)
router.register("instruments", InstrumentViewSet)
router.register("configs", UserInstrumentConfigViewSet)
router.register("surveys", DueSurveyViewSet, basename="survey")

courses_router = nested_cls(router, "courses", lookup="course_slug")
courses_router.register("assignments", AssignmentViewSet)  # option basename omitted
courses_router.register("activities", ActivityViewSet)  # option basename omitted
courses_router.register(
    "submissions", TeacherSubmissionViewSet
)  # option basename omitted
courses_router.register("grades", GradeViewSet)  # option basename omitted
courses_router.register("piece-plans", PiecePlanViewSet)

assignments_router = nested_cls(courses_router, "assignments", lookup="assignment")
assignments_router.register("submissions", SubmissionViewSet)
assignments_router.register(
    "activity-progress", ActivityProgressViewSet, basename="activity-progress"
)

attachments_router = nested_cls(assignments_router, "submissions", lookup="submission")
attachments_router.register("attachments", AttachmentViewSet)

# config_router = nested_cls(router, "users", lookup="user_username")
# config_router.register("configs", UserInstrumentConfigViewSet)

app_name = "api"
urlpatterns = router.urls
urlpatterns += [
    path("", include(courses_router.urls)),
    path("", include(assignments_router.urls)),
    path("", include(attachments_router.urls)),
]
