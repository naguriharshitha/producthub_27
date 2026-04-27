from django.shortcuts import get_object_or_404
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from .models import User
from django.contrib import messages
from django.conf import settings
from datetime import datetime
from django.db.models import F
from .models import Inventory, Order
from django.shortcuts import redirect
from .models import JobQuantity, InternalPO
from .models import Job
from .models import Finance
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from openpyxl import load_workbook
from .models import SalesCall, SalesResponse, Quote
import json
from django.http import JsonResponse
from .models import CallA
from django.http import FileResponse, HttpResponse
import os
from django.conf import settings
from .models import CallB
from openpyxl.drawing.image import Image
from django.shortcuts import get_object_or_404
from .decorators import role_required, edit_permission_required
from .models import Notification

def safe_write(ws, cell, value):
    for merged in ws.merged_cells.ranges:
        if cell in merged:
            ws[merged.start_cell.coordinate] = value
            return
    ws[cell] = value

def create_notification(msg):
    Notification.objects.create(message=msg)

    # keep only latest 5
    extra = Notification.objects.all().order_by('-created_at')[5:]
    if extra.exists():
        extra.delete()

# ================= LOGIN =================

def login_view(request):
    if request.method == 'POST':
        username = request.POST['username']
        password = request.POST['password']

        user = authenticate(request, username=username, password=password)

        if user:
            login(request, user)

            # ✅ SUPERUSER → ADMIN
            if user.is_superuser:
                return redirect('admin_dashboard')

            # ✅ ROLE BASED REDIRECT
            if user.category == 'ADMIN':
                return redirect('admin_dashboard')
            elif user.category == 'SALES':
                return redirect('sales_dashboard')
            elif user.category == 'PROCUREMENT':
                return redirect('inventory')
            elif user.category == 'FINANCE':
                return redirect('finance_dashboard')
            else:
                return redirect('management_dashboard')

    return render(request, 'login.html')


# ================= ADMIN DASHBOARD =================

@login_required
def admin_dashboard(request):
    # 🔒 ONLY ADMIN / SUPERUSER ACCESS
    if not request.user.is_superuser and request.user.category != 'ADMIN':
        return redirect('login')

    users = User.objects.all()
    return render(request, 'admin_dashboard.html', {'users': users})


# ================= ADD USER =================

@login_required
def add_user(request):
    if request.method == 'POST':
        username = request.POST['username']

        if User.objects.filter(username=username).exists():
            messages.error(request, "Username already exists")
            return redirect('admin_dashboard')

        password = make_password(request.POST['password'])
        category = request.POST['category']
        permission_by = request.POST['permission_by']

        is_staff = True if category == 'ADMIN' else False

        User.objects.create(
            username=username,
            password=password,
            category=category,
            permission_by=permission_by,
            is_staff=is_staff
        )

    return redirect('admin_dashboard')


# ================= DELETE USER =================

@login_required
def delete_user(request, user_id):
    user = get_object_or_404(User, id=user_id)
    user.delete()
    return redirect('admin_dashboard')


# ================= EDIT USER =================

@login_required
def edit_user(request, user_id):
    user = get_object_or_404(User, id=user_id)

    if request.method == 'POST':
        user.username = request.POST['username']
        user.category = request.POST['category']
        user.permission_by = request.POST['permission_by']

        if request.POST['password']:
            user.password = make_password(request.POST['password'])

        user.save()
        return redirect('admin_dashboard')

    return render(request, 'edit_user.html', {'user': user})


# ================= OTHER DASHBOARDS =================

@login_required
@role_required(['ADMIN', 'SALES', 'MANAGEMENT'])
def sales_dashboard(request):
    return render(request, 'sales_dashboard.html')


@login_required
def procurement_dashboard(request):
    return render(request, 'procurement_dashboard.html')

@login_required
@role_required(['ADMIN', 'MANAGEMENT'])
def management_dashboard(request):
    return render(request, 'management_dashboard.html')

# Start call → create new call
@login_required
@role_required(['ADMIN', 'SALES'])
def start_call(request):
    call = SalesCall.objects.create(user=request.user)
    return redirect(f"/chat/?call_id={call.id}")


# Chat page
@login_required
def chat_view(request):
    call_id = request.GET.get('call_id')
    return render(request, 'chat.html', {'call_id': call_id})


# Save each answer (AJAX)
@login_required
def save_response(request):
    if request.method == "POST":
        call_id = request.POST.get("call_id")
        question = request.POST.get("question")
        answer = request.POST.get("answer")

        call = SalesCall.objects.get(id=call_id)

        SalesResponse.objects.create(
            call=call,
            question=question,
            answer=answer
        )

        return JsonResponse({"status": "ok"})

@login_required
def recent_quotes(request):
    quotes = Quote.objects.filter(call__user=request.user)
    return render(request, 'quotes.html', {'quotes': quotes})

@login_required
def generate_quote(request, call_id):
    call = SalesCall.objects.get(id=call_id)

    responses = call.responses.all()

    # temporary content (we will improve later)
    content = "Generated Quote:\n\n"

    for r in responses:
        content += f"{r.question}: {r.answer}\n"

    quote = Quote.objects.create(
        call=call,
        content=content
    )

    return redirect('recent_quotes')

@login_required
@role_required(['ADMIN', 'PROCUREMENT', 'MANAGEMENT'])
def inventory(request):
    return render(request, 'inventory.html')


@login_required
@role_required(['ADMIN', 'PROCUREMENT', 'MANAGEMENT'])
@edit_permission_required(['ADMIN', 'PROCUREMENT'])
def current_stock(request):
    inventory = Inventory.objects.all().order_by('indoor_model')

    if request.method == "POST":
        for item in inventory:
            moq = request.POST.get(f"moq_{item.id}")
            if moq is not None:
                item.moq = int(moq)
                item.save()

                create_notification(f"{item.indoor_model} : MOQ Updated")

        return redirect('current_stock')

    return render(request, 'current_stock.html', {'inventory': inventory})


@login_required
@role_required(['ADMIN', 'PROCUREMENT', 'MANAGEMENT'])
@edit_permission_required(['ADMIN', 'PROCUREMENT'])
def items_ordered(request):
    orders = Order.objects.select_related('inventory').all().order_by('inventory__indoor_model')

    if request.method == "POST":
        for order in orders:
            qty = request.POST.get(f"qty_{order.id}")
            date = request.POST.get(f"date_{order.id}")

            if qty is not None:
                order.ordered_quantity = int(qty)

                create_notification(f"{order.inventory.indoor_model} : Order Updated")

            if date:
                order.delivery_date = date

            order.save()

        return redirect('items_ordered')

    return render(request, 'items_ordered.html', {'orders': orders})


@login_required
def product_catalog(request):
    return render(request, 'product_catalog.html')

def generate_quote(request):
    data = json.loads(request.body)

    template_path = os.path.join(settings.BASE_DIR, 'quote_templates', 'template.xlsx')
    wb = load_workbook(template_path)
    ws = wb.active

    # ---------------- HEADER ----------------
    ws['B2'] = data.get("name", "")
    ws['B3'] = data.get("area", "")   # address

    # Auto values
    ws['F2'] = f"Q-{datetime.now().strftime('%Y%m%d%H%M')}"
    ws['F3'] = datetime.now().strftime("%d-%m-%Y")

    # ---------------- ITEMS ----------------
    row_start = 6  # 🔁 adjust based on your template

    series = data.get("series")
    tonnage = data.get("tonnage", {})

    pricing = {
        "G": {"1":58550,"1.5":73000,"1.9":83100},
        "JZ":{"1":48900,"1.5":61600,"1.9":71000},
        "AMZ":{"1":45000,"1.5":54000,"1.9":63000}
    }

    total = 0
    row = row_start

    for ton, qty in tonnage.items():
        qty = int(qty)
        if qty > 0:
            price = pricing[series][ton]
            amount = price * qty

            ws[f"A{row}"] = f"{ton} Ton AC"
            ws[f"B{row}"] = qty
            ws[f"C{row}"] = price
            ws[f"D{row}"] = amount

            total += amount
            row += 1

    # ---------------- CALCULATION ----------------
    discount = float(data.get("discount", 0))
    discount_amt = total * discount / 100

    net = total - discount_amt
    gst = net * 0.18
    grand = net + gst

    # Adjust cells based on your template
    ws['D20'] = total
    ws['D21'] = discount_amt
    ws['D22'] = net
    ws['D23'] = gst
    ws['D24'] = grand

    # ---------------- SAVE FILE ----------------
    filename = f"quote_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    save_path = os.path.join(settings.MEDIA_ROOT, filename)

    wb.save(save_path)

    return JsonResponse({
        "status": "success",
        "file": filename
    })

def confirm_booking(request, call_id):
    call = SalesCall.objects.get(call_id=call_id)

    # Example: assume model is stored in call.tonnage or another field
    model = call.tonnage   # ⚠️ you may change this later

    Inventory.objects.filter(indoor_model=model).update(
        booked=F('booked') + 1
    )

    return HttpResponse("Booking Confirmed & Inventory Updated")



@login_required
@role_required(['ADMIN', 'PROCUREMENT', 'MANAGEMENT'])
@edit_permission_required(['ADMIN', 'PROCUREMENT'])
def update_delivery_status(request):

    if request.method == "POST":
        job_number = request.POST.get("job_number")
        status = request.POST.get("delivery_status")

        job = JobQuantity.objects.filter(job_number=job_number).first()

        if job:
            job.delivery_status = status
            job.save()

            # ✅ NOTIFICATION HERE
            create_notification(f"{job.job_number} : Delivery Status Updated")

        return redirect('update_delivery_status')

    return render(request, 'update_delivery_status.html')

def check_delivery_status(request):
    return render(request, 'check_delivery_status.html')

def upload_internal_po(request):
    job = None
    error = None

    # SEARCH
    job_number = request.GET.get('job_number')
    if job_number:
        job = Job.objects.filter(
            job_number=job_number,
            payment_status="Paid"
        ).first()

        if not job:
            error = "Job not found or payment not completed."

    # UPLOAD
    if request.method == "POST":
        job_id = request.POST.get('job_id')
        po_number = request.POST.get('po_number')
        po_file = request.FILES.get('po_file')

        if job_id and po_file:
            InternalPO.objects.create(
                job_id=job_id,
                po_number=po_number,
                po_file=po_file
            )
            error = "PO uploaded successfully!"

    return render(request, 'upload_internal_po.html', {
        'job': job,
        'error': error
    })

def search_internal_po(request):
    po_list = None
    error = None

    job_number = request.GET.get('job_number')

    if job_number:
        po_list = InternalPO.objects.filter(job__job_number=job_number)

        if not po_list.exists():
            error = "No PO found for this Job Number."

    return render(request, 'search_internal_po.html', {
        'po_list': po_list,
        'error': error
    })

def call_a_dashboard(request):
    return render(request, 'call_a_dashboard.html')

def call_b_dashboard(request):
    return render(request, 'call_b_dashboard.html')

def start_call_a(request):
    return render(request, 'chat.html')

def edit_call_a(request):
    return HttpResponse("Edit Call A Page")

def order_pipeline(request):
    return render(request, 'order_pipeline.html')

@login_required
@role_required(['ADMIN', 'FINANCE', 'MANAGEMENT'])
@edit_permission_required(['ADMIN', 'FINANCE'])
def finance_dashboard(request):
    if request.method == "POST":
        record_id = request.POST.get("id")
        record = Finance.objects.get(id=record_id)

        record.pi_number = request.POST.get("pi_number")
        create_notification(f"{record.job_number} : PI Status Updated")

        record.payment_status = request.POST.get("payment_status")
        create_notification(f"{record.job_number} : Payment Status Updated")

        record.receipt_number = request.POST.get("receipt_number")

        record.save()

        return redirect("finance_dashboard")

    jobs = Finance.objects.all()
    return render(request, "finance_dashboard.html", {"jobs": jobs})

@csrf_exempt
@login_required
@role_required(['ADMIN', 'SALES'])
def save_chat(request):
    if request.method == "POST":
        try:
            data = json.loads(request.body)

            if not data.get("series"):
                return JsonResponse({"error": "Series missing"}, status=400)

            tonnage = data.get("tonnage", {})
            series = data.get("series")

            pricing = {
                "G": {"1":58550,"1.5":73000,"1.9":83100},
                "JZ":{"1":48900,"1.5":61600,"1.9":71000},
                "AMZ":{"1":45000,"1.5":54000,"1.9":63000}
            }

            total = 0
            items = []

            for ton, qty in tonnage.items():
                qty = int(qty or 0)

                if qty > 0:
                    price = pricing[series][ton]
                    amount = price * qty
                    total += amount

                    items.append({
                        "desc": f"{ton} Ton AC",
                        "model": f"{series}-{ton}",
                        "qty": qty,
                        "price": price,
                        "amount": amount
                    })

            discount = float(data.get("discount", 0))
            discount_amt = total * discount / 100
            net = total - discount_amt
            gst = net * 0.18
            grand = net + gst

            # SAVE CALLA
            obj, created = CallA.objects.update_or_create(
                name=data.get("name"),
                defaults={
                    "area": data.get("area"),
                    "rooms": data.get("rooms"),
                    "room_size": data.get("room_size"),
                    "approx_area": data.get("approx_area"),
                    "series": series,
                    "ton_1": tonnage.get("1", 0),
                    "ton_1_5": tonnage.get("1.5", 0),
                    "ton_1_9": tonnage.get("1.9", 0),
                    "power": data.get("power"),
                    "discount": discount,
                    "subtotal": total,
                    "discount_amount": discount_amt,
                    "gst": gst,
                    "grand_total": grand
                }
            )

            # LOAD TEMPLATE
            template_path = os.path.join(settings.BASE_DIR, 'quote_templates', 'template.xlsx')
            wb = load_workbook(template_path)
            ws = wb.active

            # HEADER
            safe_write(ws, 'B8', data.get("name"))
            safe_write(ws, 'B9', data.get("area"))
            safe_write(ws, 'F8', f"Q-{datetime.now().strftime('%Y%m%d%H%M')}")
            safe_write(ws, 'F9', datetime.now().strftime("%d-%m-%Y"))

            # ITEMS
            row = 12
            sl = 1

            for item in items:
                ws[f"A{row}"] = sl
                ws[f"B{row}"] = item["desc"]
                ws[f"C{row}"] = "Nos"
                ws[f"D{row}"] = item["model"]
                ws[f"E{row}"] = item["qty"]
                ws[f"F{row}"] = item["price"]
                ws[f"G{row}"] = item["amount"]

                row += 1
                sl += 1

            # TOTALS
            safe_write(ws, 'F16', total)
            safe_write(ws, 'F17', gst)
            safe_write(ws, 'F18', grand)

            # SAVE FILE
            filename = f"{data.get('name').replace(' ', '_')}.xlsx"
            save_path = os.path.join(settings.MEDIA_ROOT, "quotes", filename)

            os.makedirs(os.path.dirname(save_path), exist_ok=True)
            wb.save(save_path)

            # SAVE QUOTE
            Quote.objects.update_or_create(
                customer_name=data.get("name"),
                defaults={"file": f"quotes/{filename}"}
            )

            print("SAVE SUCCESS ✅")

            return JsonResponse({"status": "success"})

        except Exception as e:
            print("ERROR:", str(e))   # 👈 THIS WILL SHOW REAL ERROR
            return JsonResponse({"error": str(e)}, status=500)

def calla_dashboard(request):
    data = CallA.objects.all().order_by("-created_at")
    return render(request, "calla_dashboard.html", {"data": data})

def calla_records(request):
    data = CallA.objects.all().order_by("-created_at")
    return render(request, "calla_records.html", {"data": data})

@csrf_exempt
@role_required(['ADMIN', 'SALES'])
def update_calla(request, id):
    if request.method == "POST":
        obj = CallA.objects.get(id=id)
        data = json.loads(request.body)

        obj.name = data.get("name")
        obj.area = data.get("area")
        obj.rooms = data.get("rooms")
        obj.room_size = data.get("room_size")
        obj.approx_area = data.get("approx_area")
        obj.series = data.get("series")

        obj.ton_1 = data.get("ton_1")
        obj.ton_1_5 = data.get("ton_1_5")
        obj.ton_1_9 = data.get("ton_1_9")

        obj.power = data.get("power")
        obj.discount = data.get("discount")

        # 🔁 RECALCULATE
        pricing = {
            "G": {"1":58550,"1.5":73000,"1.9":83100},
            "JZ":{"1":48900,"1.5":61600,"1.9":71000},
            "AMZ":{"1":45000,"1.5":54000,"1.9":63000}
        }

        total = (
            pricing[obj.series]["1"] * obj.ton_1 +
            pricing[obj.series]["1.5"] * obj.ton_1_5 +
            pricing[obj.series]["1.9"] * obj.ton_1_9
        )

        disc_amt = total * obj.discount / 100
        net = total - disc_amt
        gst = net * 0.18
        grand = net + gst

        obj.subtotal = total
        obj.discount_amount = disc_amt
        obj.gst = gst
        obj.grand_total = grand

        obj.save()

        return JsonResponse({"status":"updated"})

@csrf_exempt
def update_status(request, id):
    obj = CallA.objects.get(id=id)

    data = json.loads(request.body)
    obj.call_status = data.get("status")

    obj.save()

    return JsonResponse({"status": "updated"})

@login_required
@role_required(['ADMIN', 'SALES'])
def edit_call_a(request, id):

    obj = CallA.objects.get(id=id)

    if request.method == "POST":

        call_status = obj.call_status  # ✅ preserve

        obj.approx_area = request.POST["approx_area"]
        obj.series = request.POST["series"]
        obj.ton_1 = int(request.POST["ton_1"])
        obj.ton_1_5 = int(request.POST["ton_1_5"])
        obj.ton_1_9 = int(request.POST["ton_1_9"])
        obj.power = request.POST["power"]
        obj.discount = float(request.POST["discount"])

        pricing = {
            "G": {"1":58550,"1.5":73000,"1.9":83100},
            "JZ":{"1":48900,"1.5":61600,"1.9":71000},
            "AMZ":{"1":45000,"1.5":54000,"1.9":63000}
        }

        total = (
            pricing[obj.series]["1"] * obj.ton_1 +
            pricing[obj.series]["1.5"] * obj.ton_1_5 +
            pricing[obj.series]["1.9"] * obj.ton_1_9
        )

        disc = total * obj.discount / 100
        net = total - disc
        gst = net * 0.18
        grand = net + gst

        obj.subtotal = total
        obj.discount_amount = disc
        obj.gst = gst
        obj.grand_total = grand

        obj.call_status = call_status  # ✅ restore

        obj.save()

        # ================= GENERATE QUOTE =================

        from openpyxl import load_workbook
        import os
        from datetime import datetime

        template_path = os.path.join(settings.BASE_DIR, 'quote_templates', 'template.xlsx')
        wb = load_workbook(template_path)
        ws = wb.active

        # HEADER
        safe_write(ws, 'B8', obj.name)
        safe_write(ws, 'B9', obj.area)
        safe_write(ws, 'F8', f"Q-{datetime.now().strftime('%Y%m%d%H%M')}")
        safe_write(ws, 'F9', datetime.now().strftime("%d-%m-%Y"))

        # ITEMS
        row = 12
        sl = 1

        pricing = {
            "G": {"1": 58550, "1.5": 73000, "1.9": 83100},
            "JZ": {"1": 48900, "1.5": 61600, "1.9": 71000},
            "AMZ": {"1": 45000, "1.5": 54000, "1.9": 63000}
        }

        tonnage = {
            "1": obj.ton_1,
            "1.5": obj.ton_1_5,
            "1.9": obj.ton_1_9
        }

        for ton, qty in tonnage.items():
            if qty > 0:
                price = pricing[obj.series][ton]
                amount = price * qty

                ws[f"A{row}"] = sl
                ws[f"B{row}"] = f"{ton} Ton AC"
                ws[f"C{row}"] = "Nos"
                ws[f"D{row}"] = f"{obj.series}-{ton}"
                ws[f"E{row}"] = qty
                ws[f"F{row}"] = price
                ws[f"G{row}"] = amount

                row += 1
                sl += 1

        # TOTALS
        safe_write(ws, 'F16', obj.subtotal)
        safe_write(ws, 'F17', obj.gst)
        safe_write(ws, 'F18', obj.grand_total)

        # SAVE FILE
        filename = f"{obj.name}.xlsx"
        save_path = os.path.join(settings.MEDIA_ROOT, "quotes", filename)

        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        wb.save(save_path)

        # SAVE / REPLACE QUOTE
        Quote.objects.update_or_create(
            customer_name=obj.name,
            defaults={"file": f"quotes/{filename}"}
        )

        # ================= DONE =================

        return redirect("/search-quotes/")

    return render(request, "edit_calla.html", {"d": obj})

def search_quotes(request):
    query = request.GET.get("q")

    if query:
        quotes = Quote.objects.filter(customer_name__icontains=query).order_by("-updated_at")
    else:
        quotes = Quote.objects.all().order_by("-updated_at")[:10]

    return render(request, "search_quotes.html", {"quotes": quotes})

def download_quote(request, name):
    quote = Quote.objects.get(customer_name=name)

    if not os.path.exists(quote.file.path):
        return HttpResponse("File not found")

    return FileResponse(open(quote.file.path, "rb"), as_attachment=True)

def start_call_b(request):
    return render(request, "start_call_b.html")

def check_customer(request):
    name = request.GET.get("name", "").strip()

    if not name:
        return JsonResponse({"exists": False})

    # ✅ Case-insensitive match
    obj = CallA.objects.filter(name__iexact=name).first()

    if not obj:
        return JsonResponse({
            "exists": False
        })

    # ✅ IMPORTANT: match EXACT value "Lost"
    if obj.call_status == "Lost":
        return JsonResponse({
            "exists": False,
            "blocked": True,
            "message": "Edit call gain status to continue"
        })

    # ✅ If status is Gained → allow Call B
    return JsonResponse({
        "exists": True
    })

def save_call_b(request):
    if request.method == "POST":
        data = json.loads(request.body)

        CallB.objects.update_or_create(
            customer_name=data.get("customer_name"),  # 🔑 unique key
            defaults={
                "billing_address": data.get("billing_address"),
                "shipping_address": data.get("shipping_address"),
                "job_number": data.get("job_number"),
                "valid_for": data.get("valid_for"),
            }
        )

        return JsonResponse({"status": "saved"})

@login_required
@role_required(['ADMIN', 'SALES', 'MANAGEMENT'])
@edit_permission_required(['ADMIN', 'SALES'])
def edit_call_b(request):
    query = request.GET.get("q")

    if query:
        data = CallB.objects.filter(
            customer_name__icontains=query
        ).order_by("-created_at")
    else:
        data = CallB.objects.all().order_by("-created_at")[:10]

    return render(request, "edit_call_b.html", {"data": data})

@login_required
@role_required(['ADMIN', 'SALES', 'PROCUREMENT', 'FINANCE', 'MANAGEMENT'])
def search_ocf(request):
    query = request.GET.get("q")

    if query:
        data = CallB.objects.filter(
            customer_name__icontains=query
        ).order_by("-created_at")
    else:
        data = CallB.objects.all().order_by("-created_at")[:10]

    return render(request, "search_ocf.html", {"data": data})

def number_to_words_indian(num):
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six",
            "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
            "Thirteen", "Fourteen", "Fifteen", "Sixteen",
            "Seventeen", "Eighteen", "Nineteen"]

    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty",
            "Sixty", "Seventy", "Eighty", "Ninety"]

    def two_digit(n):
        if n < 20:
            return ones[n]
        return tens[n // 10] + (" " + ones[n % 10] if n % 10 != 0 else "")

    def three_digit(n):
        h = n // 100
        rest = n % 100
        if h and rest:
            return ones[h] + " Hundred " + two_digit(rest)
        elif h:
            return ones[h] + " Hundred"
        else:
            return two_digit(rest)

    crore = num // 10000000
    num %= 10000000

    lakh = num // 100000
    num %= 100000

    thousand = num // 1000
    num %= 1000

    hundred = num

    result = ""

    if crore:
        result += three_digit(crore) + " Crore "
    if lakh:
        result += three_digit(lakh) + " Lakh "
    if thousand:
        result += three_digit(thousand) + " Thousand "
    if hundred:
        result += three_digit(hundred)

    return result.strip() + " Rupees Only"

def generate_ocf_excel(obj):

    template_path = os.path.join(settings.BASE_DIR, 'quote_templates', 'ocf_template.xlsx')
    wb = load_workbook(template_path)
    ws = wb.active

    # ================= FETCH CALL A =================
    calla = CallA.objects.filter(name=obj.customer_name).first()

    if not calla:
        raise Exception("Call A data not found")

    # ================= CUSTOMER BLOCK =================

    safe_write(ws, 'A8', f"Bill To: {obj.customer_name}")
    safe_write(ws, 'A9', f"Billing Address: {obj.billing_address}")
    safe_write(ws, 'A11', f"Shipping Address: {obj.shipping_address}")

    # ================= RIGHT SIDE =================

    quote = Quote.objects.filter(customer_name=obj.customer_name).first()
    quote_no = f"QN-{quote.id}" if quote else "QN-NA"

    safe_write(ws, 'E8', f"Quote No: {quote_no}")
    safe_write(ws, 'E9', f"Date: {datetime.now().strftime('%d-%m-%Y')}")
    safe_write(ws, 'E10', f"Job No: {obj.job_number}")
    safe_write(ws, 'E11', f"Valid for: {obj.valid_for} Days")

    # ================= ITEMS =================

    pricing = {
        "G": {"1":58550,"1.5":73000,"1.9":83100},
        "JZ":{"1":48900,"1.5":61600,"1.9":71000},
        "AMZ":{"1":45000,"1.5":54000,"1.9":63000}
    }

    model_map = {
        "G": {"1":"MSY-G12","1.5":"MSY-G18","1.9":"MSY-G24"},
        "JZ":{"1":"MSY-JZ12","1.5":"MSY-JZ18","1.9":"MSY-JZ24"},
        "AMZ":{"1":"MSY-AMZ12","1.5":"MSY-AMZ18","1.9":"MSY-AMZ24"}
    }

    tonnage = {
        "1": calla.ton_1,
        "1.5": calla.ton_1_5,
        "1.9": calla.ton_1_9
    }

    rows = [14, 15, 16]

    # ✅ CLEAR OLD ROWS (FIX)
    for row in rows:
        for col in ['A','B','C','D','E','F','G']:
            ws[f"{col}{row}"] = ""

    i = 0
    total = 0

    # ✅ FIXED ORDER LOOP (FIX)
    for ton in ["1", "1.5", "1.9"]:
        qty = tonnage[ton]

        if qty > 0 and i < 3:
            row = rows[i]

            price = pricing[calla.series][ton]
            amount = price * qty

            safe_write(ws, f'A{row}', i + 1)
            safe_write(ws, f'B{row}', f"{ton} TR 3 Star")
            safe_write(ws, f'C{row}', "Nos")
            safe_write(ws, f'D{row}', model_map[calla.series][ton])
            safe_write(ws, f'E{row}', qty)
            safe_write(ws, f'F{row}', price)
            safe_write(ws, f'G{row}', amount)

            total += amount
            i += 1

    # ================= TOTALS =================

    gst = total * 0.18
    grand = total + gst

    safe_write(ws, 'G17', total)
    safe_write(ws, 'G18', gst)
    safe_write(ws, 'G19', grand)

    # ================= AMOUNT IN WORDS =================

    words = number_to_words_indian(round(grand))
    safe_write(ws, 'A18', f"Amount In Words: {words}")

    # ================= SAVE =================

    filename = f"OCF_{obj.customer_name.replace(' ', '_')}.xlsx"
    save_path = os.path.join(settings.MEDIA_ROOT, "ocf", filename)

    os.makedirs(os.path.dirname(save_path), exist_ok=True)
    wb.save(save_path)

    return f"ocf/{filename}"

def generate_ocf(request):
    if request.method == "POST":
        data = json.loads(request.body)

        obj = CallB.objects.filter(
            customer_name=data.get("customer_name")
        ).first()

        if not obj:
            return JsonResponse({"error": "Call B not found"}, status=404)

        try:
            file_path = generate_ocf_excel(obj)

            # ✅ ADD THESE 2 LINES HERE
            obj.ocf_file = file_path
            obj.save()
            return JsonResponse({
                "status": "success",
                "file": file_path
            })
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

        return JsonResponse({
            "status": "success",
            "file": file_path
        })

def edit_call_b_form(request, id):

    obj = get_object_or_404(CallB, id=id)   # ✅ safer

    if request.method == "POST":

        obj.billing_address = request.POST.get("billing_address")
        obj.shipping_address = request.POST.get("shipping_address")
        obj.job_number = request.POST.get("job_number")
        obj.valid_for = request.POST.get("valid_for")

        obj.save()

        # 🔥 GENERATE OCF AGAIN
        file_path = generate_ocf_excel(obj)
        obj.ocf_file = file_path
        obj.save()

        return redirect("/search-ocf/")

    return render(request, "edit_call_b_form.html", {"d": obj})

def download_ocf(request, id):
    obj = CallB.objects.get(id=id)

    file_path = os.path.join(
        settings.MEDIA_ROOT,
        "ocf",
        f"OCF_{obj.customer_name.replace(' ', '_')}.xlsx"
    )

    if not os.path.exists(file_path):
        return HttpResponse("File not found ❌")

    return FileResponse(open(file_path, "rb"), as_attachment=True)