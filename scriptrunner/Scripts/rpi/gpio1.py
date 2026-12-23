# Source - https://stackoverflow.com/q
# Posted by Brian Schultz, modified by community. See post 'Timeline' for change history
# Retrieved 2025-11-30, License - CC BY-SA 4.0

import RPi.GPIO as GPIO
import time
import smtplib

GPIO.setmode(GPIO.BCM)

GPIO.setwarnings(False)

# Set GPIO 17 to act as input, and set it's state...this is the pins for the button
GPIO.setup(17,GPIO.IN, pull_up_down=GPIO.PUD_UP)
# Set GPIO 2 as an output, this will trigger the Sainsmart relay card 
GPIO.setup(2,GPIO.OUT)
GPIO.output(2,GPIO.HIGH)

while True:
# monitor the status of the INPUT GPIO 17, when button is preessed, trigger GPIO 2 OUTPUT
    input_state = GPIO.input(17)
    if input_state == False:
        print('Button Pressed')
        GPIO.output(2, GPIO.LOW)
        print ("RELAY FIRED")
        time.sleep(1.0);
        GPIO.output(2, GPIO.HIGH)
        time.sleep(0.5)
        # initialize connection to our email server we will use  here
        smtp = smtplib.SMTP('server.com', port='587')
        smtp.ehlo()  # send the extended hello to our server
        smtp.starttls()  # tell server we want to communicate with TLS encryption
        smtp.login('user@server.com', 'passwordhere')  # login to our email server
        # send our email message 'msg' to our boss
        smtp.sendmail('user@server.com', ['recip1@domain1.com', 'recip2@domain2.com'], "Content Of Email")
        smtp.quit()  # finally, don't forget to close the connection
        time.sleep(0.5)
GPIO.cleanup()

