from django.urls import path

from . import views

app_name = 'papers'

urlpatterns = [
    path('health/', views.health, name='health'),
    path('topic/', views.topic, name='topic'),
    path('ask/', views.ask_view, name='ask'),
    path('papers/', views.PaperList.as_view(), name='paper-list'),
    path('papers/<int:pk>/', views.PaperDetail.as_view(), name='paper-detail'),
    path('papers/<int:pk>/correct/', views.correct, name='paper-correct'),
    path('papers/<int:pk>/crux/', views.make_crux, name='paper-crux'),
    path('papers/<int:pk>/trace/', views.trace, name='paper-trace'),
]
