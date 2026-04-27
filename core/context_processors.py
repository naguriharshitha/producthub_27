from .models import Notification, Inventory, Order

def global_notifications(request):
    notifications = Notification.objects.all().order_by('-created_at')[:5]

    alerts = []

    # 🔥 MOQ ALERT LOGIC (ONLY INVENTORY)
    if request.path.startswith('/current-stock') or request.path.startswith('/items-ordered'):
        orders = Order.objects.select_related('inventory').all()

        for order in orders:
            inv = order.inventory

            total = inv.available() + order.ordered_quantity

            if total <= inv.moq:
                alerts.append(f"⚠ Please maintain stock of {inv.indoor_model}")

    return {
        'notifications': notifications,
        'alerts': alerts
    }