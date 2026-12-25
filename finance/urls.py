from django.urls import path
from . import views

urlpatterns = [
    path('', views.finance_home_view, name='finance_home'),

    # Ledger
    path('ledger/', views.ledger_view, name='finance_ledger'),
    path('ledger/export/excel/', views.ledger_export_excel_view, name='finance_ledger_export_excel'),
    path('ledger/export/pdf/', views.ledger_export_pdf_view, name='finance_ledger_export_pdf'),

    # Trial balance
    path('trial-balance/', views.trial_balance_view, name='finance_trial_balance'),
    path('trial-balance/export/excel/', views.trial_balance_export_excel_view, name='finance_trial_balance_export_excel'),
    path('trial-balance/export/pdf/', views.trial_balance_export_pdf_view, name='finance_trial_balance_export_pdf'),

    # Vouchers (double-entry)
    path('vouchers/', views.vouchers_view, name='finance_vouchers'),
    path('vouchers/create/', views.voucher_create_view, name='finance_voucher_create'),
    path('vouchers/deleted/', views.deleted_vouchers_view, name='finance_deleted_vouchers'),
    path('vouchers/<int:pk>/', views.voucher_detail_view, name='finance_voucher_detail'),
    path('vouchers/<int:pk>/delete/', views.voucher_delete_view, name='finance_voucher_delete'),
    path('vouchers/<int:pk>/post/', views.voucher_post_view, name='finance_voucher_post'),
    path('vouchers/<int:pk>/unlock/', views.voucher_unlock_view, name='finance_voucher_unlock'),

    # Chart of accounts
    path('account-heads/', views.account_heads_view, name='finance_account_heads'),
    path('account-heads/create/', views.account_head_create_view, name='finance_account_head_create'),
    path('account-heads/<int:pk>/edit/', views.account_head_edit_view, name='finance_account_head_edit'),
    path('account-heads/<int:pk>/delete/', views.account_head_delete_view, name='finance_account_head_delete'),

    # Offices
    path('offices/', views.offices_view, name='finance_offices'),
    path('offices/create/', views.office_create_view, name='finance_office_create'),
    path('offices/<int:pk>/edit/', views.office_edit_view, name='finance_office_edit'),
    path('offices/<int:pk>/delete/', views.office_delete_view, name='finance_office_delete'),

    # Expense categories
    path('expense-categories/', views.expense_categories_view, name='finance_expense_categories'),
    path('expense-categories/create/', views.expense_category_create_view, name='finance_expense_category_create'),
    path('expense-categories/<int:pk>/edit/', views.expense_category_edit_view, name='finance_expense_category_edit'),
    path('expense-categories/<int:pk>/delete/', views.expense_category_delete_view, name='finance_expense_category_delete'),
    path('expense-categories/<int:pk>/toggle-active/', views.expense_category_toggle_active_view, name='finance_expense_category_toggle_active'),

    # Office expenses
    path('office-expenses/', views.office_expenses_view, name='finance_office_expenses'),
    path('office-expenses/create/', views.office_expense_create_view, name='finance_office_expense_create'),
    path('office-expenses/<int:pk>/edit/', views.office_expense_edit_view, name='finance_office_expense_edit'),
    path('office-expenses/<int:pk>/approve/', views.office_expense_approve_view, name='finance_office_expense_approve'),
    path('office-expenses/<int:pk>/pay/', views.office_expense_pay_view, name='finance_office_expense_pay'),
    path('office-expense-report/', views.office_expense_report_view, name='finance_office_expense_report'),

    # Project costs
    path('project-costs/', views.project_costs_view, name='finance_project_costs'),
    path('project-costs/create/', views.project_cost_create_view, name='finance_project_cost_create'),
    path('project-costs/<int:pk>/edit/', views.project_cost_edit_view, name='finance_project_cost_edit'),
    path('project-costs/<int:pk>/approve/', views.project_cost_approve_view, name='finance_project_cost_approve'),
    path('project-costs/<int:pk>/pay/', views.project_cost_pay_view, name='finance_project_cost_pay'),
    path('project-costs/<int:pk>/delete/', views.project_cost_delete_view, name='finance_project_cost_delete'),

    # Project finance (budget + investment)
    path('projects/', views.project_finance_view, name='finance_project_finance'),
    path('projects/<int:pk>/budget/', views.project_budget_edit_view, name='finance_project_budget'),
    path('projects/<int:pk>/investment/', views.project_investment_edit_view, name='finance_project_investment'),
]
