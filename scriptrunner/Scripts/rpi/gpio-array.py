# Source - https://stackoverflow.com/a
# Posted by Kosro
# Retrieved 2025-11-30, License - CC BY-SA 4.0

import RPi.GPIO as GPIO
import time
import smtplib

# Setup
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)

# Define your input and output GPIO pins
input_pins = [17, 27]  # Replace with your input GPIO numbers
output_pins = [2, 3]   # Replace with your output GPIO numbers

# Setup GPIO inputs and outputs
for pin in input_pins:
    GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)

for pin in output_pins:
    GPIO.setup(pin, GPIO.OUT)
    GPIO.output(pin, GPIO.HIGH)

try:
    while True:
        # Loop through each input pin and check its state
        for i, input_pin in enumerate(input_pins):
            input_state = GPIO.input(input_pin)
            if input_state == False:
                print(f'Button {i + 1} Pressed')
                GPIO.output(output_pins[i], GPIO.LOW)
                print(f"RELAY {i + 1} FIRED")
                time.sleep(1.0)
                GPIO.output(output_pins[i], GPIO.HIGH)
                time.sleep(0.5)

                # Send an email
                smtp = smtplib.SMTP('server.com', port='587')
                smtp.ehlo()
                smtp.starttls()
                smtp.login('user@server.com', 'passwordhere')
                smtp.sendmail('user@server.com', ['recip1@domain1.com', 'recip2@domain2.com'], f"Button {i + 1} Pressed - Content Of Email")
                smtp.quit()
                time.sleep(0.5)

except KeyboardInterrupt:
    # Clean up GPIO on CTRL+C exit
    GPIO.cleanup()
finally:
    # Clean up GPIO on normal exit
    GPIO.cleanup()

