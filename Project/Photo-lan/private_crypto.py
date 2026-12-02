"""Контейнеры AES-256-GCM. Буферы секретов блокируются в памяти, обнуляются и не сериализуются."""
import base64
import ctypes
import json
import mmap
import os
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from photo_paths import PhotoError

CHUNK=8*1024**2
MAX_SQL=32*1024**2
PROFILE={'name':'Argon2id','memory_kib':65536,'iterations':3,'lanes':4}


def wipe(buffer):
    if buffer is not None:
        if isinstance(buffer,memoryview):buffer[:]=b'\0'*len(buffer)
        else:ctypes.memset(ctypes.addressof(ctypes.c_char.from_buffer(buffer)),0,len(buffer)) if len(buffer) else None


class Secret:
    """Отдельная анонимная страница, закреплённая через mlock и исключённая из дампов Linux."""
    def __init__(self):
        self.memory=mmap.mmap(-1,mmap.PAGESIZE);self.closed=False
        self.address=ctypes.addressof(ctypes.c_char.from_buffer(self.memory))
        if os.name=='nt':
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            self.unlock=lambda:kernel.VirtualUnlock(ctypes.c_void_p(self.address),ctypes.c_size_t(mmap.PAGESIZE))
            ok=kernel.VirtualLock(ctypes.c_void_p(self.address),ctypes.c_size_t(mmap.PAGESIZE))
        else:
            libc=ctypes.CDLL(None,use_errno=True)
            self.unlock=lambda:libc.munlock(ctypes.c_void_p(self.address),ctypes.c_size_t(mmap.PAGESIZE))
            ok=libc.mlock(ctypes.c_void_p(self.address),ctypes.c_size_t(mmap.PAGESIZE))==0
            if ok and hasattr(self.memory,'madvise') and hasattr(mmap,'MADV_DONTDUMP'):self.memory.madvise(mmap.MADV_DONTDUMP)
        if not ok:self.close();raise PhotoError('Не удалось защитить ключ в ОЗУ: проверьте лимит locked memory процесса',503)

    def view(self):
        if self.closed:raise PhotoError('Альбом заблокирован',423)
        return memoryview(self.memory)[:32]

    def close(self):
        if self.closed:return
        ctypes.memset(self.address,0,mmap.PAGESIZE);self.unlock();self.closed=True
        self.memory.close()

    def __del__(self):
        if hasattr(self,'closed') and not self.closed:
            try:self.close()
            except Exception:pass


def derive(phrase,salt):
    try:valid=isinstance(phrase,bytearray) and 8<=len(phrase.decode('utf8'))<=1024
    except UnicodeDecodeError:valid=False
    if not valid:raise PhotoError('Введите свою секретную фразу: от 8 до 1024 символов')
    result=Secret()
    try:
        target=result.view()
        try:Argon2id(salt=salt,length=32,iterations=3,lanes=4,memory_cost=65536).derive_into(phrase,target)
        finally:target.release()
        return result
    except BaseException:result.close();raise


def object_key(secret,album,object_id,kind):
    result=Secret();source=secret.view();target=result.view()
    try:
        HKDF(algorithm=hashes.SHA256(),length=32,salt=album.encode(),info=encode(['PhotoLAN-private',2,object_id,kind])).derive_into(source,target)
        return result
    except BaseException:
        source.release();target.release();result.close();raise
    finally:source.release();target.release()


def encode(value):return json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()
def b64(value):return base64.b64encode(value).decode('ascii')
def unb64(value,size):
    try:
        result=base64.b64decode(value,validate=True)
        if len(result)!=size:raise ValueError()
        return result
    except (ValueError,TypeError):raise PhotoError('Повреждён заголовок закрытого альбома',503) from None


def descriptor(object_id,size,kind):
    if type(size) is not int or not 0<=size<=CHUNK*2**32:raise PhotoError('Недопустимый размер файла')
    return {'id':object_id,'size':size,'kind':kind,'prefix':b64(os.urandom(8)),'chunks':max(1,(size+CHUNK-1)//CHUNK)}


def part_length(desc,index):
    if type(index) is not int or not 0<=index<desc['chunks']:raise PhotoError('Некорректный номер части')
    return min(CHUNK,desc['size']-index*CHUNK)


def aad(album,desc,index):return encode(['PhotoLAN-private',2,album,desc['id'],desc['kind'],index,part_length(desc,index),desc['size'],desc['chunks']])


def encrypt(secret,nonce,data,associated):
    key=secret.view();output=bytearray(len(data)+15)
    try:
        context=Cipher(algorithms.AES256(key),modes.GCM(nonce)).encryptor();context.authenticate_additional_data(associated)
        written=context.update_into(data,output);context.finalize()
        del output[written:];output.extend(context.tag);return output
    except BaseException:wipe(output);raise
    finally:key.release()


def decrypt(secret,nonce,cipher,associated):
    if len(cipher)<16:raise PhotoError('Нарушена целостность закрытого альбома',422)
    key=secret.view();output=bytearray(len(cipher)-16+15)
    try:
        context=Cipher(algorithms.AES256(key),modes.GCM(nonce,bytes(cipher[-16:]))).decryptor();context.authenticate_additional_data(associated)
        written=context.update_into(memoryview(cipher)[:-16],output);context.finalize();del output[written:];return output
    except InvalidTag:wipe(output);raise PhotoError('Неверная секретная фраза или повреждены зашифрованные данные',422) from None
    except BaseException:wipe(output);raise
    finally:key.release()


def crypt_part(secret,album,desc,index,data,opening=False):
    length=part_length(desc,index)
    if len(data)!=length+(16 if opening else 0):raise PhotoError('Неполная часть файла',422)
    key=object_key(secret,album,desc['id'],desc['kind'])
    try:return (decrypt if opening else encrypt)(key,unb64(desc['prefix'],8)+index.to_bytes(4,'big'),data,aad(album,desc,index))
    finally:key.close()


def seal_sql(secret,album,serialized):
    if len(serialized)>MAX_SQL:raise PhotoError('Каталог альбома превысил 32 МиБ',413)
    nonce=os.urandom(12);key=object_key(secret,album,album,'sqlite')
    try:return nonce+encrypt(key,nonce,serialized,encode(['PhotoLAN-private-SQL',2,album]))
    finally:key.close()


def open_sql(secret,album,data):
    if len(data)>MAX_SQL+28 or len(data)<28:raise PhotoError('Повреждён каталог альбома',422)
    key=object_key(secret,album,album,'sqlite')
    try:return decrypt(key,data[:12],memoryview(data)[12:],encode(['PhotoLAN-private-SQL',2,album]))
    finally:key.close()
