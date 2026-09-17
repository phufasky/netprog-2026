import socket, time

s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(3)
s.connect(("10.255.255.1", 59999))
print("Connected:", s.getpeername())
time.sleep(5)
s.close()
