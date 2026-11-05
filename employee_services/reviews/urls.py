from django.urls import path

from . import hr_views, views

app_name = 'reviews'

urlpatterns = [
    path('', views.my_reviews, name='my_reviews'),
    path('guidelines/', views.guidelines, name='guidelines'),
    path('thanks/', views.thanks, name='thanks'),

    # The one link HR emails to everyone. Whoever opens it signs in first.
    path('join/<str:code>/', views.join, name='join'),

    # HR
    path('hr/', hr_views.hr_cycles, name='hr_cycles'),
    path('hr/new/', hr_views.hr_cycle_new, name='hr_cycle_new'),
    path('hr/cycle/<int:pk>/', hr_views.hr_cycle_board, name='hr_cycle_board'),
    path('hr/review/<int:pk>/', hr_views.hr_review, name='hr_review'),
    path('hr/review/<int:pk>/action/', hr_views.hr_review_action, name='hr_review_action'),
    path('hr/review/<int:pk>/pdf/', hr_views.hr_review_pdf, name='hr_review_pdf'),

    # The supervisor's and the PI's emailed link. Public: no sign-in, protected by the link's secret alone.
    path('r/<str:token>/', views.link, name='link'),

    # The employee
    path('<int:pk>/', views.employee_review, name='employee_review'),
    path('<int:pk>/pdf/', views.employee_pdf, name='employee_pdf'),
]
