from flask import Flask, request, jsonify
import psycopg2
import psycopg2.extras
import requests
import json
import bcrypt # Para seguridad de contraseñas

app = Flask(__name__)

# --- CONFIGURACIÓN ---

# Credenciales de Base de Datos
#DB_HOST = 
#DB_NAME = 
#DB_USER = 
#DB_PASS = 
# Credenciales de Mercado Pago (Sandbox)
#MP_ACCESS_TOKEN = 

# Función para conectar a la BD
def get_db_connection():
    conn = psycopg2.connect(
        host=DB_HOST,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASS
    )
    return conn

# ==========================================
# ENDPOINTS DE USUARIOS (AUTENTICACIÓN)
# ==========================================

@app.route('/crear-usuario', methods=['POST'])
def crear_usuario():
    data = request.get_json()
    nombre = data['nombre']
    contrasena_plana = data['contrasena']
    email = data.get('email', '') # Puede ser opcional

    # 1. Hashear la contraseña
    bytes = contrasena_plana.encode('utf-8')
    salt = bcrypt.gensalt()
    hash_password = bcrypt.hashpw(bytes, salt)
    hash_guardar = hash_password.decode('utf-8')

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO usuarios (nombre, contrasena, email, rol, creado_at) VALUES (%s, %s, %s, 1, NOW())",
            (nombre, hash_guardar, email)
        )
        conn.commit()
        return jsonify({"message": f"Usuario {nombre} creado exitosamente."}), 201
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        return jsonify({"message": "El email ya está registrado."}), 409
    except Exception as e:
        conn.rollback()
        print(f"Error registro: {e}")
        return jsonify({"message": str(e)}), 500
    finally:
        cur.close()
        conn.close()

@app.route('/login', methods=['POST'])
def login():
    data = request.get_json()
    email = data['email']
    contrasena_plana = data['contrasena']

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    try:
        cur.execute("SELECT id, nombre, email, contrasena FROM usuarios WHERE email = %s", (email,))
        user = cur.fetchone()
        
        if user:
            # 2. Verificar Hash
            hash_guardado = user['contrasena'].encode('utf-8')
            password_bytes = contrasena_plana.encode('utf-8')
            
            if bcrypt.checkpw(password_bytes, hash_guardado):
                return jsonify({
                    "message": "Login exitoso", 
                    "userId": user['id'],
                    "nombre": user['nombre'],
                    "email": user['email']
                }), 200
            else:
                return jsonify({"message": "Contraseña incorrecta"}), 401
        else:
            return jsonify({"message": "Usuario no encontrado"}), 404
    except Exception as e:
        print(f"Error login: {e}")
        return jsonify({"message": str(e)}), 500
    finally:
        cur.close()
        conn.close()

# ==========================================
# ENDPOINTS DE PRODUCTOS
# ==========================================

@app.route('/bebidas', methods=['GET'])
def get_bebidas():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    try:
        # Incluimos el precio en la consulta
        cur.execute("SELECT id, nombre, descripcion, image_url, precio FROM bebidas")
        bebidas = cur.fetchall()
        
        resultado = []
        for b in bebidas:
            item = dict(b)
            # Convertimos Decimal a float para JSON
            item['precio'] = float(b['precio']) 
            resultado.append(item)
            
        return jsonify(resultado), 200
    except Exception as e:
        print(f"Error bebidas: {e}")
        return jsonify({"message": str(e)}), 500
    finally:
        cur.close()
        conn.close()

# ==========================================
# ENDPOINTS DE PAGOS (MERCADO PAGO)
# ==========================================

@app.route('/iniciar-pago-mp', methods=['POST'])
def iniciar_pago_mp():
    try:
        data = request.get_json()
        total = data.get('total', 0.0)

        url = "https://api.mercadopago.com/checkout/preferences"
        headers = {
            "Authorization": f"Bearer {MP_ACCESS_TOKEN}",
            "Content-Type": "application/json"
        }
        
        body = {
            "items": [
                {
                    "title": "Pedido GeoMix",
                    "quantity": 1,
                    "currency_id": "MXN",
                    "unit_price": float(total)
                }
            ],
            "back_urls": {
                "success": "geomix://pago_exitoso",
                "failure": "geomix://pago_fallido",
                "pending": "geomix://pago_pendiente"
            },
            "auto_return": "approved"
        }

        response = requests.post(url, headers=headers, json=body)
        
        if response.status_code == 201:
            pref = response.json()
            # Devolvemos el link para abrir en el navegador
            return jsonify({"init_point": pref["init_point"]}), 200
        else:
            return jsonify({"message": "Error al crear preferencia MP", "error": response.json()}), 400

    except Exception as e:
        print(f"Error MercadoPago: {e}")
        return jsonify({"message": str(e)}), 500

# ==========================================
# ENDPOINTS DE PEDIDOS
# ==========================================

@app.route('/crear-pedido', methods=['POST'])
def create_order():
    data = request.get_json()
    usuario_id = data['usuario_id']
    total_pedido = data.get('total', 0.0)
    items = data['items'] # Lista de {id_bebida, cantidad}

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # 1. Crear el Pedido General con el TOTAL
        cur.execute(
            "INSERT INTO pedidos (usuario_id, estado, fecha, total) VALUES (%s, 1, NOW(), %s) RETURNING id_pedido",
            (usuario_id, total_pedido)
        )
        id_pedido = cur.fetchone()[0]

        # 2. Insertar cada bebida del pedido
        for item in items:
            cur.execute(
                "INSERT INTO pedidos_bebidas (id_pedido, bebida_id, cantidad) VALUES (%s, %s, %s)",
                (id_pedido, item['id_bebida'], item['cantidad'])
            )

        conn.commit()
        return jsonify({"message": "Pedido creado", "id_pedido": id_pedido}), 201

    except Exception as e:
        conn.rollback()
        print(f"Error crear-pedido: {e}")
        return jsonify({"message": str(e)}), 500
    finally:
        cur.close()
        conn.close()

@app.route('/pedidos/<int:usuario_id>', methods=['GET'])
def get_pedidos(usuario_id):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    try:
        # Traemos pedidos con su TOTAL
        cur.execute("SELECT id_pedido, fecha, estado, total FROM pedidos WHERE usuario_id = %s ORDER BY fecha DESC", (usuario_id,))
        pedidos = cur.fetchall()
        
        resultado_final = []

        for pedido in pedidos:
            # Traemos los detalles de cada bebida incluyendo PRECIO
            cur.execute("""
                SELECT pb.cantidad, b.nombre, b.descripcion, b.image_url, b.precio
                FROM pedidos_bebidas pb
                JOIN bebidas b ON pb.bebida_id = b.id
                WHERE pb.id_pedido = %s
            """, (pedido['id_pedido'],))
            bebidas = cur.fetchall()

            pedido_con_bebidas = {
                "id": pedido['id_pedido'],
                "fecha_creacion": pedido['fecha'].isoformat(),
                "estado": pedido['estado'],
                "total": float(pedido['total']),
                "items": [{
                    "nombre_producto": b['nombre'], 
                    "cantidad": b['cantidad'], 
                    "detalles": b['descripcion'],
                    "image_url": b['image_url'],
                    "precio": float(b['precio'])
                } for b in bebidas]
            }
            resultado_final.append(pedido_con_bebidas)
            
        return jsonify(resultado_final), 200

    except Exception as e:
        print(f"Error get-pedidos: {e}")
        return jsonify({"message": str(e)}), 500
    finally:
        cur.close()
        conn.close()

# ==========================================
# INICIO DEL SERVIDOR
# ==========================================

if __name__ == '__main__':
    # Escucha en todas las interfaces de red (0.0.0.0) puerto 5000
    app.run(host='0.0.0.0', port=5000, debug=True)