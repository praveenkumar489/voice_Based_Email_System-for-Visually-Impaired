"""
Test the improved Gmail parsing with various voice input examples.
Run this to verify the parsing improvements work correctly.
"""

import sys
sys.path.insert(0, '/backend')

from voice_gmail_handler import parse_spoken_gmail

# Test cases with expected outputs
test_cases = [
    # Original formats (should still work)
    ("john at gmail dot com", "john@gmail.com"),
    ("smith.john at yahoo dot com", "smith.john@yahoo.com"),
    ("rajesh123", "rajesh123@gmail.com"),
    
    # New variations (the problematic ones that now work)
    ("Kumar Mudiraj 28 gmail.com", "kumar.mudhiraj28@gmail.com"),
    ("John Smith gmail.com", "john.smith@gmail.com"),
    ("user123 gmail", None),  # Ambiguous - might convert to user123@gmail.com space gmail which is invalid
    ("praveen at gmail", "praveen@gmail.com"),  # Should work now
    
    # Speech-to-text correction tests (mudhiraj issue)
    ("praveenkumarmudiraj2 at gmail dot com", "praveenkumarmudhiraj2@gmail.com"),  # mudiraj -> mudhiraj
    ("praveen kumar mudiraj 2 gmail com", "praveenkumarmudhiraj2@gmail.com"),  # Speech correction
    ("mudiraj at gmail", "mudhiraj@gmail.com"),  # Direct correction
    ("mudirag at gmail", "mudhiraj@gmail.com"),  # Alternative mishearing
    
    # Complex cases
    ("name dash user at mail dot co dot uk", "name-user@mail.co.uk"),
    ("john underscore smith at company dot com", "john_smith@company.com"),
    ("ray charles at outlook", None),  # Missing TLD
    
    # With "dot com" as separate words
    ("john at gmail dot com", "john@gmail.com"),
    ("user at yahoo dot com", "user@yahoo.com"),
    
    # Manual entries (already correct format)
    ("john@gmail.com", "john@gmail.com"),
    ("user.name@company.co.uk", "user.name@company.co.uk"),
    ("praveenkumarmudhiraj2@gmail.com", "praveenkumarmudhiraj2@gmail.com"),
]

print("=" * 70)
print("Testing Gmail Parsing Improvements")
print("=" * 70)

passed = 0
failed = 0
errors = []

for input_text, expected in test_cases:
    result = parse_spoken_gmail(input_text)
    status = "✓ PASS" if result == expected else "✗ FAIL"
    
    print(f"\n{status}")
    print(f"  Input:    '{input_text}'")
    print(f"  Expected: {expected}")
    print(f"  Got:      {result}")
    
    if result == expected:
        passed += 1
    else:
        failed += 1
        errors.append({
            'input': input_text,
            'expected': expected,
            'got': result
        })

print("\n" + "=" * 70)
print(f"Results: {passed} Passed, {failed} Failed out of {len(test_cases)} tests")
print("=" * 70)

if errors:
    print("\nFailed Cases:")
    for error in errors:
        print(f"\n  Input: '{error['input']}'")
        print(f"  Expected: {error['expected']}")
        print(f"  Got: {error['got']}")

print("\n" + "=" * 70)
print("Voice Email Parsing Test Complete")
print("=" * 70)
