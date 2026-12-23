"""Bezpečné spojenie s internetom.

Python pozná iba certifikáty, ktoré už má Windows uložené. Na novšom počítači môže niektorý chýbať a služba potom „neodpovedá“.
Preto ich overuje priamo Windows ako pri prehliadači, chýbajúci si vie stiahnuť, a poslednou zálohou je zoznam z balíka certifi."""
import ssl
import urllib.request

import certifi
import truststore


def setup():
    """Od tejto chvíle platí pre každé urlopen v appke."""
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(certifi.where())
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.HTTPSHandler(context=context)))
