from django.urls import path

from .signin import signin_page

urlpatterns = [
    path('', signin_page, name='signin'),
]
