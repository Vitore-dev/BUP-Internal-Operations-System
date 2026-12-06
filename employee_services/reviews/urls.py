from django.urls import path

from . import evaluation_views, hr_views, views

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

    # Performance Evaluation (a second form type): HR's pages, then the supervisor's private link (no sign-in)
    path('hr/evaluations/', evaluation_views.hr_rounds, name='eval_hr_rounds'),
    path('hr/evaluations/new/', evaluation_views.hr_round_new, name='eval_hr_round_new'),
    path('hr/evaluations/round/<int:pk>/', evaluation_views.hr_round, name='eval_hr_round'),
    path('hr/evaluations/<int:pk>/', evaluation_views.hr_detail, name='eval_hr_detail'),
    path('hr/evaluations/<int:pk>/action/', evaluation_views.hr_action, name='eval_hr_action'),
    path('hr/evaluations/<int:pk>/pdf/', evaluation_views.hr_pdf, name='eval_hr_pdf'),
    path('e/join/<str:code>/', evaluation_views.join, name='eval_join'),
    path('e/<str:token>/', evaluation_views.supervisor_list, name='eval_link'),
    path('e/<str:token>/<int:pk>/', evaluation_views.supervisor_form, name='eval_form'),

    # The supervisor's and the PI's emailed link. Public: no sign-in, protected by the link's secret alone.
    path('r/<str:token>/', views.link, name='link'),

    # The employee
    path('<int:pk>/', views.employee_review, name='employee_review'),
    path('<int:pk>/pdf/', views.employee_pdf, name='employee_pdf'),
]
