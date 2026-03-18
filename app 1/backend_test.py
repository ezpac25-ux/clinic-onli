import requests
import sys
import json
import io
from datetime import datetime, timedelta

class ClinicAPITester:
    def __init__(self, base_url="https://clinica-agendamento-2.preview.emergentagent.com/api"):
        self.base_url = base_url
        self.tokens = {}  # Store tokens for different users
        self.users = {}   # Store user data
        self.specialties = []  # Store created specialties
        self.schedules = []    # Store created schedules
        self.appointments = [] # Store created appointments
        self.tests_run = 0
        self.tests_passed = 0

    def run_test(self, name, method, endpoint, expected_status, data=None, token=None, files=None):
        """Run a single API test"""
        url = f"{self.base_url}/{endpoint}"
        headers = {'Content-Type': 'application/json'}
        
        if token:
            headers['Authorization'] = f'Bearer {token}'
        
        if files:
            # Remove Content-Type for file uploads
            headers.pop('Content-Type', None)

        self.tests_run += 1
        print(f"\n🔍 Testing {name}...")
        print(f"   URL: {url}")
        
        try:
            if method == 'GET':
                response = requests.get(url, headers=headers)
            elif method == 'POST':
                if files:
                    response = requests.post(url, data=data, files=files, headers=headers)
                else:
                    response = requests.post(url, json=data, headers=headers)
            elif method == 'PATCH':
                response = requests.patch(url, json=data, headers=headers)
            elif method == 'DELETE':
                response = requests.delete(url, headers=headers)

            success = response.status_code == expected_status
            if success:
                self.tests_passed += 1
                print(f"✅ Passed - Status: {response.status_code}")
                try:
                    return True, response.json()
                except:
                    return True, {}
            else:
                print(f"❌ Failed - Expected {expected_status}, got {response.status_code}")
                try:
                    error_detail = response.json()
                    print(f"   Error: {error_detail}")
                except:
                    print(f"   Response: {response.text}")
                return False, {}

        except Exception as e:
            print(f"❌ Failed - Error: {str(e)}")
            return False, {}

    def test_user_registration(self, name, email, password, role):
        """Test user registration"""
        success, response = self.run_test(
            f"Register {role} user",
            "POST",
            "auth/register",
            200,
            data={
                "name": name,
                "email": email,
                "password": password,
                "role": role
            }
        )
        
        if success and 'access_token' in response:
            self.tokens[role] = response['access_token']
            self.users[role] = response['user']
            print(f"   Token stored for {role}")
            return True
        return False

    def test_user_login(self, email, password, role):
        """Test user login"""
        success, response = self.run_test(
            f"Login {role} user",
            "POST",
            "auth/login",
            200,
            data={
                "email": email,
                "password": password
            }
        )
        
        if success and 'access_token' in response:
            self.tokens[role] = response['access_token']
            self.users[role] = response['user']
            print(f"   Token updated for {role}")
            return True
        return False

    def test_get_me(self, role):
        """Test get current user info"""
        success, response = self.run_test(
            f"Get {role} user info",
            "GET",
            "auth/me",
            200,
            token=self.tokens.get(role)
        )
        return success

    def test_create_specialty(self, name, description):
        """Test creating specialty (admin only)"""
        success, response = self.run_test(
            "Create specialty",
            "POST",
            "specialties",
            200,
            data={
                "name": name,
                "description": description
            },
            token=self.tokens.get('admin')
        )
        
        if success and 'id' in response:
            self.specialties.append(response)
            print(f"   Specialty created with ID: {response['id']}")
            return True
        return False

    def test_get_specialties(self):
        """Test getting all specialties (public)"""
        success, response = self.run_test(
            "Get all specialties",
            "GET",
            "specialties",
            200
        )
        
        if success and isinstance(response, list):
            print(f"   Found {len(response)} specialties")
            return True
        return False

    def test_create_schedule(self, specialty_id, date, time):
        """Test creating schedule (admin only)"""
        success, response = self.run_test(
            "Create schedule",
            "POST",
            "schedules",
            200,
            data={
                "specialty_id": specialty_id,
                "date": date,
                "time": time,
                "is_available": True
            },
            token=self.tokens.get('admin')
        )
        
        if success and 'id' in response:
            self.schedules.append(response)
            print(f"   Schedule created with ID: {response['id']}")
            return True
        return False

    def test_get_available_schedules(self, specialty_id=None):
        """Test getting available schedules"""
        endpoint = "schedules/available"
        if specialty_id:
            endpoint += f"?specialty_id={specialty_id}"
            
        success, response = self.run_test(
            "Get available schedules",
            "GET",
            endpoint,
            200
        )
        
        if success and isinstance(response, list):
            print(f"   Found {len(response)} available schedules")
            return True
        return False

    def test_get_all_schedules(self):
        """Test getting all schedules (admin only)"""
        success, response = self.run_test(
            "Get all schedules (admin)",
            "GET",
            "schedules",
            200,
            token=self.tokens.get('admin')
        )
        
        if success and isinstance(response, list):
            print(f"   Found {len(response)} total schedules")
            return True
        return False

    def test_create_appointment(self, specialty_id, schedule_id, notes="Test appointment"):
        """Test creating appointment (client)"""
        success, response = self.run_test(
            "Create appointment",
            "POST",
            "appointments",
            200,
            data={
                "specialty_id": specialty_id,
                "schedule_id": schedule_id,
                "notes": notes
            },
            token=self.tokens.get('client')
        )
        
        if success and 'id' in response:
            self.appointments.append(response)
            print(f"   Appointment created with ID: {response['id']}")
            return True
        return False

    def test_get_appointments(self, role):
        """Test getting appointments"""
        success, response = self.run_test(
            f"Get appointments ({role})",
            "GET",
            "appointments",
            200,
            token=self.tokens.get(role)
        )
        
        if success and isinstance(response, list):
            print(f"   Found {len(response)} appointments for {role}")
            return True
        return False

    def test_update_appointment_status(self, appointment_id, status):
        """Test updating appointment status (operator)"""
        success, response = self.run_test(
            "Update appointment status",
            "PATCH",
            f"appointments/{appointment_id}/status?status={status}",
            200,
            token=self.tokens.get('operator')
        )
        return success

    def test_get_users(self, role):
        """Test getting users (admin/operator only)"""
        success, response = self.run_test(
            f"Get users ({role})",
            "GET",
            "users",
            200,
            token=self.tokens.get(role)
        )
        
        if success and isinstance(response, list):
            print(f"   Found {len(response)} users")
            return True
        return False

    def test_get_clients(self, role):
        """Test getting clients (admin/operator only)"""
        success, response = self.run_test(
            f"Get clients ({role})",
            "GET",
            "users/clients",
            200,
            token=self.tokens.get(role)
        )
        
        if success and isinstance(response, list):
            print(f"   Found {len(response)} clients")
            return True
        return False

    def test_upload_exam(self, client_id, title, description="Test exam"):
        """Test uploading exam (operator)"""
        # Create a mock PDF file
        pdf_content = b"%PDF-1.4\n1 0 obj\n<<\n/Type /Catalog\n/Pages 2 0 R\n>>\nendobj\n2 0 obj\n<<\n/Type /Pages\n/Kids [3 0 R]\n/Count 1\n>>\nendobj\n3 0 obj\n<<\n/Type /Page\n/Parent 2 0 R\n/MediaBox [0 0 612 792]\n>>\nendobj\nxref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000074 00000 n \n0000000120 00000 n \ntrailer\n<<\n/Size 4\n/Root 1 0 R\n>>\nstartxref\n179\n%%EOF"
        
        files = {
            'file': ('test_exam.pdf', io.BytesIO(pdf_content), 'application/pdf')
        }
        
        data = {
            'client_id': client_id,
            'title': title,
            'description': description
        }
        
        success, response = self.run_test(
            "Upload exam",
            "POST",
            "exams/upload",
            200,
            data=data,
            files=files,
            token=self.tokens.get('operator')
        )
        
        if success and 'id' in response:
            print(f"   Exam uploaded with ID: {response['id']}")
            return True
        return False

    def test_get_exams(self, role):
        """Test getting exams"""
        success, response = self.run_test(
            f"Get exams ({role})",
            "GET",
            "exams",
            200,
            token=self.tokens.get(role)
        )
        
        if success and isinstance(response, list):
            print(f"   Found {len(response)} exams for {role}")
            return True
        return False

    def test_permission_denied(self, endpoint, method, role, expected_status=403):
        """Test that certain endpoints deny access to unauthorized roles"""
        success, response = self.run_test(
            f"Permission test - {role} accessing {endpoint}",
            method,
            endpoint,
            expected_status,
            token=self.tokens.get(role)
        )
        return success

    def test_invalid_login(self):
        """Test login with invalid credentials"""
        success, response = self.run_test(
            "Invalid login test",
            "POST",
            "auth/login",
            401,
            data={
                "email": "invalid@test.com",
                "password": "wrongpassword"
            }
        )
        return success

def main():
    print("🏥 Starting Clinic Management System API Tests")
    print("=" * 60)
    
    tester = ClinicAPITester()
    
    # Test user registration
    print("\n📝 TESTING USER REGISTRATION")
    if not tester.test_user_registration("Admin Teste", "admin@teste.com", "senha123", "admin"):
        print("❌ Admin registration failed, stopping tests")
        return 1
    
    if not tester.test_user_registration("Operador Teste", "operador@teste.com", "senha123", "operator"):
        print("❌ Operator registration failed, stopping tests")
        return 1
    
    if not tester.test_user_registration("Cliente Teste", "cliente@teste.com", "senha123", "client"):
        print("❌ Client registration failed, stopping tests")
        return 1

    # Test authentication
    print("\n🔐 TESTING AUTHENTICATION")
    tester.test_get_me("admin")
    tester.test_get_me("operator")
    tester.test_get_me("client")
    tester.test_invalid_login()

    # Test admin functionality
    print("\n👑 TESTING ADMIN FUNCTIONALITY")
    if not tester.test_create_specialty("Cardiologia", "Especialidade do coração"):
        print("❌ Failed to create first specialty")
        return 1
    
    if not tester.test_create_specialty("Dermatologia", "Cuidados com a pele"):
        print("❌ Failed to create second specialty")
        return 1
    
    tester.test_get_specialties()
    
    # Create schedules using the created specialties
    if len(tester.specialties) >= 2:
        cardio_id = tester.specialties[0]['id']
        dermato_id = tester.specialties[1]['id']
        
        tester.test_create_schedule(cardio_id, "2025-02-15", "10:00")
        tester.test_create_schedule(cardio_id, "2025-02-15", "14:00")
        tester.test_create_schedule(dermato_id, "2025-02-16", "09:00")
    
    tester.test_get_all_schedules()
    tester.test_get_users("admin")
    tester.test_get_clients("admin")

    # Test client functionality
    print("\n👤 TESTING CLIENT FUNCTIONALITY")
    tester.test_get_available_schedules()
    if len(tester.specialties) > 0:
        tester.test_get_available_schedules(tester.specialties[0]['id'])
    
    # Create appointment
    if len(tester.schedules) > 0 and len(tester.specialties) > 0:
        tester.test_create_appointment(
            tester.specialties[0]['id'],
            tester.schedules[0]['id'],
            "Primeira consulta"
        )
    
    tester.test_get_appointments("client")
    tester.test_get_exams("client")

    # Test operator functionality
    print("\n🏥 TESTING OPERATOR FUNCTIONALITY")
    tester.test_get_clients("operator")
    tester.test_get_appointments("operator")
    
    # Upload exam for client
    if 'client' in tester.users:
        client_id = tester.users['client']['id']
        tester.test_upload_exam(client_id, "Exame de Sangue", "Hemograma completo")
    
    tester.test_get_exams("operator")
    
    # Update appointment status
    if len(tester.appointments) > 0:
        tester.test_update_appointment_status(tester.appointments[0]['id'], "confirmed")

    # Test permissions
    print("\n🔒 TESTING PERMISSIONS")
    tester.test_permission_denied("specialties", "POST", "client")
    tester.test_permission_denied("schedules", "POST", "client")
    tester.test_permission_denied("users", "GET", "client")
    tester.test_permission_denied("exams/upload", "POST", "client")

    # Print final results
    print(f"\n📊 FINAL RESULTS")
    print("=" * 60)
    print(f"Tests run: {tester.tests_run}")
    print(f"Tests passed: {tester.tests_passed}")
    print(f"Tests failed: {tester.tests_run - tester.tests_passed}")
    print(f"Success rate: {(tester.tests_passed / tester.tests_run * 100):.1f}%")
    
    if tester.tests_passed == tester.tests_run:
        print("🎉 All tests passed!")
        return 0
    else:
        print("⚠️  Some tests failed. Check the output above for details.")
        return 1

if __name__ == "__main__":
    sys.exit(main())