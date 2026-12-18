import collections
import csv
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.timezone import now

from rest_framework import permissions
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.mixins import ListModelMixin, RetrieveModelMixin, UpdateModelMixin
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.viewsets import GenericViewSet, ModelViewSet

from rest_framework.authtoken.models import Token
from rest_framework.authtoken.views import ObtainAuthToken

from invitations.utils import get_invitation_model
from invitations.exceptions import AlreadyAccepted, AlreadyInvited, UserRegisteredEmail
from invitations.forms import CleanEmailMixin

from .serializers import (
    UserSerializer,
    UserInstrumentSerializer,
    UserInstrumentConfigSerializer,
)
from .serializers import (
    UserSerializer,
    UserInstrumentSerializer,
    UserInstrumentConfigSerializer,
)
from teleband.courses.models import Enrollment, Course
from teleband.studies.services import due_surveys
from teleband.users.models import InstrumentConfig
from django.db.models import Q

User = get_user_model()
Invitation = get_invitation_model()


class IsRelevantTeacherUpdate(permissions.IsAuthenticated):
    def has_object_permission(self, request, view, obj):
        if view.action not in ["update", "partial_update"]:
            return True

        # only permissible if request.user is a teacher of obj in any existing class
        return Enrollment.objects.filter(
            user=obj,
            course__in=Course.objects.filter(
                enrollment__user=request.user, enrollment__role__name="Teacher"
            ),
            role__name="Student",
        ).exists()


class UserViewSet(RetrieveModelMixin, ListModelMixin, UpdateModelMixin, GenericViewSet):
    serializer_class = UserSerializer
    queryset = User.objects.all()
    lookup_field = "username"
    permission_classes = [IsRelevantTeacherUpdate & permissions.IsAuthenticated]

    def get_queryset(self, *args, **kwargs):
        if self.action in ["update", "partial_update"]:
            # Users enrolled in a course taught by the requesting teacher. The
            # previous implementation hardcoded user__username="admin" (a bug --
            # it scoped to the literal "admin" user's courses, not the requester)
            # and materialized the course list with a per-row Python loop.
            teacher_course_ids = Course.objects.filter(
                enrollment__user=self.request.user,
                enrollment__role__name="Teacher",
            )
            return self.queryset.filter(
                enrollment__course__in=teacher_course_ids
            ).distinct()
        assert isinstance(self.request.user.id, int)
        return self.queryset.filter(id=self.request.user.id)

    def get_serializer_class(self):
        if self.action in ["update", "partial_update"]:
            return UserInstrumentSerializer
        return self.serializer_class

    @action(detail=False)
    def me(self, request):
        serializer = UserSerializer(request.user, context={"request": request})
        return Response(status=status.HTTP_200_OK, data=serializer.data)

    @action(detail=False, methods=["get", "post"])
    def onboarding(self, request):
        """First-time teacher setup checklist. GET reports progress; POST marks
        setup finished, which requires a course with at least one student.
        Surveys are reported but never required."""
        user = request.user
        course = (
            Course.objects.filter(
                enrollment__user=user, enrollment__role__name="Teacher"
            )
            .order_by("id")
            .first()
        )
        student_count = (
            Enrollment.objects.filter(course=course, role__name="Student").count()
            if course
            else 0
        )

        if request.method == "POST" and user.onboarded_at is None:
            if not student_count:
                return Response(
                    status=status.HTTP_400_BAD_REQUEST,
                    data={"detail": "Create a course and add students first."},
                )
            user.onboarded_at = now()
            user.save(update_fields=["onboarded_at"])

        return Response(
            {
                "onboarded_at": user.onboarded_at,
                "surveys_due": len(due_surveys(user)),
                "course": course and {"slug": course.slug, "name": course.name},
                "student_count": student_count,
            }
        )

    @action(
        detail=False, methods=["post"], permission_classes=[permissions.IsAdminUser]
    )
    def bulk_create_teachers(self, request):
        users_file = request.FILES["file"]
        contents = "".join([line.decode("utf-8") for line in users_file.readlines()])
        reader = csv.reader(StringIO(contents))

        teacher_group = Group.objects.get(name="Teacher")

        response = collections.defaultdict(list)

        for row in reader:
            # based on https://github.com/bee-keeper/django-invitations/blob/9069002f1a0572ae37ffec21ea72f66345a8276f/invitations/views.py#L63
            invitee = row[0]
            try:
                validate_email(invitee)
                CleanEmailMixin().validate_invitation(invitee)
                invite = Invitation.create(invitee, group=teacher_group)
            except ValidationError:
                response["invalid"].append({invitee: "invalid email"})
            except AlreadyAccepted:
                response["invalid"].append({invitee: "already accepted"})
            except AlreadyInvited:
                response["invalid"].append({invitee: "pending invite"})
            except UserRegisteredEmail:
                response["invalid"].append({invitee: "user registered email"})
            else:
                invite.send_invitation(request)
                response["valid"].append({invitee: "invited"})

        return Response(status=status.HTTP_200_OK, data=response)


class IsAuthForDelete(permissions.IsAuthenticated):
    def has_permission(self, request, view):
        if request.method == "DELETE":
            return super().has_permission(request, view)
        return True


class LoginThrottle(SimpleRateThrottle):
    """Limit password attempts per username, so one account can't be
    brute-forced. Keyed on the username rather than the client IP because
    the API sits behind a load balancer, where the IP isn't reliable."""

    scope = "login"

    def get_cache_key(self, request, view):
        if request.method != "POST":
            return None
        username = str(request.data.get("username", "")).strip().lower()
        if not username:
            return None
        return self.cache_format % {"scope": self.scope, "ident": username}


class DailyLoginThrottle(LoginThrottle):
    scope = "login_daily"


class ObtainDeleteAuthToken(ObtainAuthToken):
    permission_classes = [IsAuthForDelete]
    throttle_classes = [LoginThrottle, DailyLoginThrottle]

    def delete(self, request, *args, **kwargs):
        try:
            Token.objects.get(user=request.user).delete()
            return Response(status=status.HTTP_200_OK)
        except Token.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

    # with thanks to https://chatgpt.com/share/66ee4879-8d84-800f-b18c-7d63efbb2c43
    def post(self, request, *args, **kwargs):
        # Call the original implementation to get the authenticated user and token
        response = super().post(request, *args, **kwargs)
        token = Token.objects.get(key=response.data["token"])
        user = token.user

        # Update last_login and save the user instance
        user.last_login = now()
        user.save()

        # Return the response with the token and any additional data
        return response


class UserInstrumentConfigViewSet(ModelViewSet):
    serializer_class = UserInstrumentConfigSerializer
    queryset = InstrumentConfig.objects.all()

    def get_queryset(self):
        if self.action in ("list", "retrieve"):
            return InstrumentConfig.objects.filter(
                Q(user=self.request.user) | Q(user=None)
            )
        # Shared configs (user=None) can be read by everyone but changed by
        # no one here; you can only change or delete your own.
        return InstrumentConfig.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


obtain_delete_auth_token = ObtainDeleteAuthToken.as_view()
