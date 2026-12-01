import socket


def is_online(host, port, timeout=0.2):

    try:

        sock = socket.create_connection(
            (host, port),
            timeout=timeout
        )

        sock.close()

        return True

    except:

        return False
