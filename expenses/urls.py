from django.urls import path

from core import views_protected_media

from . import views

urlpatterns = [
    path('', views.expenses_view, name='expenses'),
    # Receipt downloads go through the gated view in `core`, not `/media/`.
    # `Expense.receipt_attachment` uses `protected_storage`, so the bytes live
    # outside the root Caddy serves and this is the only way to reach them
    # (finding EXP-SEC-06). The name and path must stay exactly as written:
    # `expenses/models.py::RECEIPT_DOWNLOAD_URL_NAME` reverses the name and
    # falls back to this literal path if the route is ever missing.
    path('<int:pk>/receipt/', views_protected_media.expense_receipt_download_view,
         name='expense_receipt_download'),
    path('create/', views.expense_create_view, name='expense_create'),
    path('<int:pk>/edit/', views.expense_edit_view, name='expense_edit'),
    path('<int:pk>/', views.expense_detail_view, name='expense_detail'),
    path('<int:pk>/delete/', views.expense_delete_view, name='expense_delete'),
    path('<int:pk>/approve/', views.expense_approve_view, name='expense_approve'),
    path('<int:pk>/reject/', views.expense_reject_view, name='expense_reject'),
    path('<int:pk>/mark-paid/', views.expense_mark_paid_view, name='expense_mark_paid'),
]