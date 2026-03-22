from datetime import datetime, timedelta
from flask import Flask, request, render_template, jsonify
from pymongo import MongoClient
from bson.objectid import ObjectId
import os
import certifi
from werkzeug.utils import secure_filename
import requests  # <--- NEW IMPORT FOR AI INTEGRATION

app = Flask(__name__)

# Configuration for file uploads
UPLOAD_FOLDER = 'static/uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB limit

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

print("Starting Flask Server...")

# MongoDB Connection
client = MongoClient("mongodb+srv://aryanandha006_db_user:P183kst1Sa1H06s0@cluster0.5bfc3c9.mongodb.net/", tlsCAFile=certifi.where())
db = client["DonorConnect"]
donors = db["Users"]
blood_requests = db["blood_requests"]
donor_responses = db["donor_responses"]

print("Databases:", client.list_database_names())
print("Collections:", db.list_collection_names())

@app.route("/")
def home():
    return render_template("index.html")

# --------------------------------------------------
# CREATE BLOOD REQUEST (WITH AI OCR INTEGRATION)
# --------------------------------------------------
@app.route('/blood/request', methods=['POST'])
def create_blood_request():
    # 1. Collect Manual Fallback Data (if AI fails)
    manual_patient_name = request.form.get("patient_name")
    manual_blood_group = request.form.get("blood_group")
    hospital_name = request.form.get("hospital_name", "General Hospital")
    manual_phone = request.form.get("phone_number")
    manual_age = request.form.get("patient_age")
    requester_details = request.form.get("requester_details")

    # --- CRITICAL FIX: Establish defaults here so they exist globally in the function ---
    file_path = None
    patient_name = manual_patient_name
    final_blood_group = manual_blood_group
    phone_number = manual_phone       # Now it exists even if no image is uploaded
    patient_age = manual_age          # Now it exists even if no image is uploaded
    ai_raw_notes = ""
    latitude = request.form.get("latitude")
    longitude = request.form.get("longitude")

    # 2. Handle File Upload & Call Gautham's AI
    if 'request_image' in request.files:
        file = request.files['request_image']
        if file and file.filename != '':
            filename = secure_filename(file.filename)
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(file_path)

            print("\n--- 🤖 CALLING INTELLIGENCE LAYER ---")
            try:
                with open(file_path, 'rb') as img_file:
                    ai_url = "https://bootlessly-unsnared-arla.ngrok-free.dev/intelligence/ocr"
                    response = requests.post(ai_url, files={'image': img_file}, timeout=30)
                    
                    if response.status_code == 200:
                        ai_res = response.json()
                        if ai_res.get("status") == "success":
                            # PROCESS THE EXTRACTED DATA
                            data = ai_res.get("extracted_data", {})
                            
                            # Overwrite defaults with AI findings
                            patient_name = data.get("patient_name", manual_patient_name)
                            final_blood_group = data.get("blood_group", manual_blood_group)
                            ai_raw_notes = data.get("notes", "")
                            phone_number = data.get("phone", manual_phone)
                            patient_age = data.get("age", manual_age)

                            # Use AI coordinates if they exist, otherwise keep manual ones
                            latitude = data.get("latitude") if data.get("latitude") else latitude
                            longitude = data.get("longitude") if data.get("longitude") else longitude

                            print(f"✅ AI EXTRACTED: Patient: {patient_name}, Group: {final_blood_group}")
                            print(f"📍 AI COORDINATES: {latitude}, {longitude}")
                    else:
                        print(f"⚠️ AI API Error: {response.status_code}")
            except Exception as e:
                print(f"❌ Connection Failed: {e}")

    # 3. Create the Database Document (Matching your Schema)
    new_request = {
        "patient_name": patient_name,
        "hospital": hospital_name,
        "blood_group": final_blood_group,     
        "phone": phone_number,               
        "age": patient_age,                  
        "details": requester_details,
        "ai_assisted": True if ai_raw_notes else False, 
        "ocr_raw_text": ai_raw_notes,
        "status": "pending",                  
        "created_at": datetime.now(),
        "created_by": ObjectId() # Placeholder for login link
    }

    # Process GeoJSON Location (Required for your Proximity Search)
    if latitude and longitude and str(latitude).strip() != "" and str(longitude).strip() != "":
        try:
            new_request["location"] = {
                "type": "Point",
                "coordinates": [float(longitude), float(latitude)]
            }
        except ValueError:
            print("Invalid location format, skipping geo-data.")

    # 4. Save to MongoDB
    try:
        db_result = blood_requests.insert_one(new_request)
        print(f"💾 DATABASE: Saved Request ID {db_result.inserted_id}")
    except Exception as e:
        print(f"❌ DATABASE ERROR: {e}")

    # 5. Execute 3-Month Gap Filter
    print(f"\n--- 🩸 FILTERING ELIGIBLE DONORS FOR {final_blood_group} ---")
    matched_donors = get_eligible_donors(final_blood_group)

    return render_template("result.html", 
                           donors=matched_donors, 
                           patient=patient_name, 
                           requested_group=final_blood_group,
                           extracted_text=ai_raw_notes)

def get_eligible_donors(required_blood_group):
    try:
        # 1. Calculate the cutoff date (90 days ago)
        cutoff_date = datetime.now() - timedelta(days=90)
        
        # 2. Build the MongoDB Query (KEPT ARYA'S ORIGINAL QUERY)
        query = {
            "blood_group": required_blood_group,
            "$or": [
                # Condition A: Never donated before (field doesn't exist or is null)
                {"last_donated_at": {"$exists": False}},
                {"last_donated_at": None},
                {"last_donated_at": ""},
                
                # Condition B: Last donation was BEFORE the 90-day cutoff
                {"last_donated_at": {"$lt": cutoff_date}}
            ]
        }
        
        # 3. Execute the query
        eligible_donors = list(donors.find(query, {"_id": 0})) # Exclude ObjectId for JSON serialization
        
        print(f"Found {len(eligible_donors)} eligible donors for {required_blood_group}.")
        return eligible_donors

    except Exception as e:
        print(f"Error fetching eligible donors: {e}")
        return []

if __name__ == '__main__':
    app.run(debug=True, port=2080)