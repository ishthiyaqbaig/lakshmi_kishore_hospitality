"""OpenAPI support for APIViews that return manually assembled JSON objects."""

import re

from drf_spectacular.openapi import AutoSchema
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.views import APIView


class UnstructuredObjectSerializer(serializers.Serializer):
    """An object response for endpoints without a declared serializer."""


class NextCareAutoSchema(AutoSchema):
    def _get_serializer(self):
        view = self.view
        if (
            isinstance(view, APIView)
            and not isinstance(view, GenericAPIView)
            and not any(hasattr(view, name) for name in ("get_serializer", "get_serializer_class", "serializer_class"))
        ):
            return UnstructuredObjectSerializer(context=self.view.get_serializer_context() if hasattr(self.view, "get_serializer_context") else {})
        return super()._get_serializer()

    def get_operation_id(self):
        operation_id = super().get_operation_id()
        parameters = re.findall(r"\{([^}]+)\}", self.path)
        if parameters:
            operation_id += "_by_" + "_".join(parameters)
        return operation_id
