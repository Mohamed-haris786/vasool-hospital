from django.urls import path

from . import views

app_name = 'vasool_app'

urlpatterns = [
    path('', views.home, name='home'),
    path('book/', views.book, name='book'),
    path('api/slots/', views.slots_api, name='slots'),
    path('appointment/<str:confirmation_id>/', views.confirmation, name='confirmation'),
    path('reception/', views.reception, name='reception'),
    path('reception/actions/<int:pk>/', views.reception_action, name='reception_action'),
    path('reception/login/', views.reception_login, name='reception_login'),
    path('reception/logout/', views.reception_logout, name='reception_logout'),
]
