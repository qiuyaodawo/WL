from flask import Flask, render_template, request, flash, redirect, url_for, session
import pyodbc
import datetime

app = Flask(__name__)
app.secret_key = 'ecret_key_for_flash_messages'

# --- 用户认证模拟配置 ---
USERS = {
    'adminwang': {'pass': '123456', 'role': 'manager', 'link_id': 'M001'},
    'mofan': {'pass': '123123', 'role': 'driver', 'link_id': 'D101'}, # 假设 mofan 关联 D101 号司机
    'D001': {'pass': '666666', 'role': 'driver', 'link_id': 'D001'}
}

# --- 登录装饰器 ---
def login_required(role_needed=None):
    def decorator(f):
        def wrapped(*args, **kwargs):
            if 'user' not in session:
                return redirect(url_for('login'))
            if role_needed and session.get('role') != role_needed:
                flash(f'权限不足: 需要 {role_needed} 权限', 'error')
                return redirect(url_for('index'))
            return f(*args, **kwargs)
        wrapped.__name__ = f.__name__
        return wrapped
    return decorator

# --- 数据库连接配置 ---
# 请根据你的实际情况修改 SERVER, UID, PWD
conn_str = (
    r'DRIVER={ODBC Driver 18 for SQL Server};'
    r'SERVER=localhost;'  # 如果是本机，通常是 localhost 或 .
    r'DATABASE=WL;'
    r'Trusted_Connection=yes;'
    r'TrustServerCertificate=yes;'
)

def get_db_connection():
    conn = pyodbc.connect(conn_str)
    return conn

# --- Helper Functions (新增辅助函数) ---
def get_all_fleets(manager_id=None):
    """获取所有车队列表"""
    conn = get_db_connection()
    cursor = conn.cursor()
    if manager_id:
        # 修正：从 Manager 表通过 manager_id 找到 fleet_id，再关联 Fleet 表
        cursor.execute("""
            SELECT F.fleet_id, F.fleet_name 
            FROM Fleet F
            JOIN Manager M ON F.fleet_id = M.fleet_id
            WHERE M.manager_id = ?
        """, (manager_id,))
    else:
        cursor.execute("SELECT fleet_id, fleet_name FROM Fleet")
    fleets = cursor.fetchall()
    conn.close()
    return fleets

def get_all_centers():
    """获取所有配送中心"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT center_id, name FROM Distribution_Center")
    centers = cursor.fetchall()
    conn.close()
    return centers

def get_all_drivers(fleet_id=None):
    """获取所有司机"""
    conn = get_db_connection()
    cursor = conn.cursor()
    if fleet_id:
        cursor.execute("SELECT driver_id, name FROM Driver WHERE fleet_id = ?", (fleet_id,))
    else:
        cursor.execute("SELECT driver_id, name FROM Driver")
    drivers = cursor.fetchall()
    conn.close()
    return drivers

def get_all_vehicles():
    """获取所有车辆信息"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT plate_number, status, max_weight, max_volume, fleet_id FROM Vehicle")
    vehicles = cursor.fetchall()
    conn.close()
    return vehicles

def get_dashboard_stats(role, link_id):
    """获取首页仪表盘所需的实时数据"""
    conn = get_db_connection()
    cursor = conn.cursor()
    data = {}

    if role == 'driver':
        # 司机: 最近完成的运单
        try:
            cursor.execute("SELECT TOP 5 order_id, destination, status, finish_time FROM Orders WHERE driver_id = ? AND status = '已完成' ORDER BY finish_time DESC", (link_id,))
            data['recent_completed'] = cursor.fetchall()
        except:
            data['recent_completed'] = []
            
    elif role == 'manager':
        # 主管: 看到自己管理的车队的情况
        try:
            # 1. 获取管理的 fleet_id
            # 修正：从 Manager 表查 fleet_id，并关联 Fleet 表获取名称
            cursor.execute("""
                SELECT F.fleet_id, F.fleet_name 
                FROM Fleet F
                JOIN Manager M ON F.fleet_id = M.fleet_id
                WHERE M.manager_id = ?
            """, (link_id,))
            fleet_row = cursor.fetchone()
            
            if fleet_row:
                fleet_id = fleet_row[0]
                
                data['fleet_name'] = fleet_row[1]
                
                # 司机列表
                cursor.execute("SELECT driver_id, name, license_level, phone FROM Driver WHERE fleet_id = ?", (fleet_id,))
                data['drivers'] = cursor.fetchall()
                
                # 车辆列表
                cursor.execute("SELECT plate_number, status, max_weight, max_volume FROM Vehicle WHERE fleet_id = ?", (fleet_id,))
                data['vehicles'] = cursor.fetchall()
                
                # 运单列表 (关联到该车队的车辆)
                cursor.execute("""
                    SELECT o.order_id, o.destination, o.status, o.driver_id, o.vehicle_id 
                    FROM Orders o
                    WHERE o.vehicle_id IN (SELECT plate_number FROM Vehicle WHERE fleet_id = ?)
                    ORDER BY o.order_id DESC
                """, (fleet_id,))
                data['orders'] = cursor.fetchall()
            else:
                data['error'] = '未找到关联的车队信息'
        except Exception as e:
            data['error'] = str(e)

    conn.close()
    return data

@app.route('/')
@login_required()
def index():
    try:
        stats = get_dashboard_stats(session.get('role'), session.get('link_id'))
    except Exception as e:
        stats = None
        flash(f'数据库连接提示: {str(e)}', 'info')
    return render_template('index.html', stats=stats)

# --- Login / Logout ---
@app.route('/login', methods=('GET', 'POST'))
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        user_data = USERS.get(username)
        if user_data and user_data['pass'] == password:
            session['user'] = username
            session['role'] = user_data['role']
            session['link_id'] = user_data.get('link_id') # 获取关联ID (如果有)
            flash(f'欢迎回来, {username} ({user_data["role"]})', 'success')
            return redirect(url_for('index'))
        else:
            flash('账号或密码错误', 'error')
            
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('已退出登录', 'info')
    return redirect(url_for('login'))

# --- 2. 基础信息管理 (录入司机/车辆) ---
@app.route('/add_basic', methods=('GET', 'POST'))
@login_required('manager')
def add_basic():
    if request.method == 'POST':
        form_type = request.form['type']
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            if form_type == 'driver':
                # 录入司机
                cursor.execute(
                    "INSERT INTO Driver (driver_id, name, license_level, phone, fleet_id) VALUES (?, ?, ?, ?, ?)",
                    (request.form['driver_id'], request.form['name'], request.form['license'], request.form['phone'], request.form['fleet_id'])
                )
                flash('成功录入司机: ' + request.form['name'], 'success')
            elif form_type == 'vehicle':
                # 录入车辆
                cursor.execute(
                    "INSERT INTO Vehicle (plate_number, max_weight, max_volume, status, fleet_id) VALUES (?, ?, ?, ?, ?)",
                    (request.form['plate'], request.form['weight'], request.form['volume'], '空闲', request.form['fleet_id'])
                )
                flash('成功录入车辆: ' + request.form['plate'], 'success')
            conn.commit()
        except Exception as e:
            flash(f'录入失败: {str(e)}', 'error')
        finally:
            conn.close()
    
    # 获取车队列表供下拉菜单使用
    try:
        if session.get('role') == 'manager':
            fleets = get_all_fleets(session.get('link_id'))
        else:
            fleets = get_all_fleets()
    except:
        fleets = []
    
    return render_template('add_basic.html', fleets=fleets)

# --- 3. 运单分配 (核心：触发器拦截测试) ---
@app.route('/assign_order', methods=('GET', 'POST'))
@login_required('manager')
def assign_order():
    if request.method == 'POST':
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            # 尝试插入运单
            # 注意：如果触发器拦截，会抛出 pyodbc.ProgrammingError
            cursor.execute(
                """INSERT INTO Orders (order_id, weight, volume, destination, vehicle_id, driver_id, status, finish_time) 
                   VALUES (?, ?, ?, ?, ?, ?, '待分配', NULL)""",
                (request.form['order_id'], request.form['weight'], request.form['volume'], 
                 request.form['dest'], request.form['vehicle_id'], request.form['driver_id'])
            )
            conn.commit()
            flash('运单分配成功！', 'success')
        except pyodbc.ProgrammingError as e:
            error_msg = str(e)
            # 捕获我们在 SQL Server 触发器里写的 RAISERROR 文本
            if "拒绝分配" in error_msg or "超载" in error_msg:
                flash(f'拦截警告：车辆超载！触发器已阻止该操作。', 'error')
            else:
                flash(f'数据库错误: {error_msg}', 'error')
        except Exception as e:
            flash(f'系统错误: {str(e)}', 'error')
        finally:
            conn.close()
    
    # 获取数据供下拉菜单使用
    try:
        if session.get('role') == 'manager':
            # 获取fleet_id
            conn_temp = get_db_connection()
            cur_temp = conn_temp.cursor()
            # 修正：从 Manager 表查 fleet_id
            cur_temp.execute("SELECT fleet_id FROM Manager WHERE manager_id = ?", (session.get('link_id'),))
            ft_row = cur_temp.fetchone()
            manager_fleet_id = ft_row[0] if ft_row else None
            conn_temp.close()
            
            drivers = get_all_drivers(manager_fleet_id)
            # 同样需要 get_all_vehicles 支持 fleet_id 过滤
            conn = get_db_connection()
            cursor = conn.cursor()
            if manager_fleet_id:
                cursor.execute("SELECT plate_number, status, max_weight, max_volume, fleet_id FROM Vehicle WHERE fleet_id = ?", (manager_fleet_id,))
            else:
                cursor.execute("SELECT plate_number, status, max_weight, max_volume, fleet_id FROM Vehicle WHERE 1=0") # No fleet found
            vehicles = cursor.fetchall()
            conn.close()
        else:
            drivers = get_all_drivers()
            vehicles = get_all_vehicles()
    except:
        drivers = []
        vehicles = []

    return render_template('order.html', drivers=drivers, vehicles=vehicles)

# --- 4. 异常录入 ---
@app.route('/add_exception', methods=('GET', 'POST'))
@login_required('manager')
def add_exception():
    if request.method == 'POST':
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                """INSERT INTO Exception_Record (occur_time, type, fine, status, driver_id, vehicle_id) 
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (datetime.datetime.now(), request.form['type'], request.form['fine'], '未处理', 
                 request.form['driver_id'], request.form['vehicle_id'])
            )
            conn.commit()
            flash('异常记录已上报', 'success')
        except Exception as e:
            flash(f'上报失败: {str(e)}', 'error')
        finally:
            conn.close()

    try:
        drivers = get_all_drivers()
        vehicles = get_all_vehicles()
    except:
        drivers = []
        vehicles = []
    return render_template('exception.html', drivers=drivers, vehicles=vehicles)

# --- 5. 综合查询 (车队资源 / 司机绩效 / 报表) ---
@app.route('/query', methods=('GET', 'POST'))
@login_required()
def query():
    results = None
    query_type = ''
    summary_data = None
    query_info = {}
    
    # 权限检查
    role = session.get('role')
    link_id = session.get('link_id')
    
    if request.method == 'POST':
        query_type = request.form.get('query_type')
        
        # 司机只能查 driver_perf 且只能查自己
        if role == 'driver':
            if query_type != 'driver_perf':
                flash('权限拒绝：司机只能查询个人绩效', 'error')
                return redirect(url_for('query'))
            
            # 强制修正 ID 为已登录司机的 ID
            request_driver_id = request.form.get('driver_id')
            if request_driver_id != link_id:
                # 如果前端篡改了ID，或者只是为了安全，强制覆盖
                # 这里我们假设前端只显示该司机的选项，但后端必须兜底
                # flash('注意：只能查询您自己的信息', 'info')
                pass
            
            # 无论前端传什么，对于司机角色，强制查自己
            target_driver_id = link_id
        else:
            # 经理可以用前端传来的任意ID
            target_driver_id = request.form.get('driver_id')
            
        conn = get_db_connection()
        cursor = conn.cursor()
        
        try:
            if query_type == 'fleet_resource':
                # (仅经理可用，已在前文逻辑通过 driver/manager 区分，如果是 driver 选这个类型会进上面的拒绝分支)
                if role == 'driver': 
                     flash('权限不足', 'error') 
                else: 
                    # 查询车队车辆状态
                    center_id = request.form['center_id']
                    
                    # 获取中心名称以显示详情
                    cursor.execute("SELECT name FROM Distribution_Center WHERE center_id = ?", (center_id,))
                    row = cursor.fetchone()
                    center_name = row[0] if row else "未知中心"
                    query_info = {'id': center_id, 'name': center_name}

                    cursor.execute("""
                        SELECT v.plate_number, v.status, v.max_weight, f.fleet_name 
                        FROM Vehicle v 
                        JOIN Fleet f ON v.fleet_id = f.fleet_id 
                        WHERE f.center_id = ?""", (center_id,))
                    results = cursor.fetchall()
                
            elif query_type == 'driver_perf':
                # 调用存储过程 SP_Track_Driver_Performance
                # 使用确定好的 target_driver_id
                start_date = request.form['start_date']
                end_date = request.form['end_date']
                
                # 获取司机姓名
                cursor.execute("SELECT name FROM Driver WHERE driver_id = ?", (target_driver_id,))
                row = cursor.fetchone()
                driver_name = row[0] if row else "未知司机"
                query_info = {'id': target_driver_id, 'name': driver_name, 'start': start_date, 'end': end_date}

                # 在 SQL 中声明变量接收 OUTPUT，然后 SELECT 出来作为第二个结果集
                sql = """
                DECLARE @count INT;
                EXEC SP_Track_Driver_Performance ?, ?, ?, @count OUTPUT;
                SELECT @count AS TotalOrders;
                """
                cursor.execute(sql, (target_driver_id, start_date, end_date))
                
                # 1. 获取第一个结果集 (异常记录列表)
                if cursor.description:
                    results = cursor.fetchall()
                else:
                    results = []
                
                # 2. 移动到第二个结果集 (TotalOrders)
                if cursor.nextset():
                    summary_row = cursor.fetchone()
                    if summary_row:
                        summary_data = summary_row[0] # 总运单数
                        
            elif query_type == 'fleet_stats':
                if role == 'driver': 
                     flash('权限不足', 'error') 
                else:
                    # 调用存储过程 SP_Calc_Fleet_Performance
                    fleet_id = request.form['fleet_id']
                    month_str = request.form['month_str'] # 格式 2026-01-01
                    
                    # 获取车队名称
                    cursor.execute("SELECT fleet_name FROM Fleet WHERE fleet_id = ?", (fleet_id,))
                    row = cursor.fetchone()
                    fleet_name = row[0] if row else "未知车队"
                    query_info = {'id': fleet_id, 'name': fleet_name, 'month': month_str}

                    sql = "EXEC SP_Calc_Fleet_Performance ?, ?"
                    cursor.execute(sql, (fleet_id, month_str))
                    results = cursor.fetchall() # 这里返回的是单行报表数据
                
        except Exception as e:
            flash(f'查询失败: {str(e)}', 'error')
        finally:
            conn.close()
            
    # 获取数据供下拉菜单使用
    try:
        centers = get_all_centers()
        
        # 权限控制下拉列表
        role = session.get('role')
        link_id = session.get('link_id')
        
        if role == 'manager':
            # 经理只能查自己的车队和自己的司机
            # 先找fleet_id
            conn_temp = get_db_connection()
            cur_temp = conn_temp.cursor()
            # 修正：从 Manager 表查 fleet_id
            cur_temp.execute("SELECT fleet_id FROM Manager WHERE manager_id = ?", (link_id,))
            ft_row = cur_temp.fetchone()
            manager_fleet_id = ft_row[0] if ft_row else None
            conn_temp.close()
            
            fleets = get_all_fleets(link_id)
            drivers = get_all_drivers(manager_fleet_id)
        else:
            # 司机或其他（按原逻辑）
            fleets = get_all_fleets()
            drivers = get_all_drivers()
            
    except:
        centers = []
        drivers = []
        fleets = []
        
    return render_template('query.html', results=results, query_type=query_type, summary=summary_data, query_info=query_info,
                           centers=centers, drivers=drivers, fleets=fleets)

# --- 6. 历史日志查看 (History Logs) ---
@app.route('/logs')
@login_required('manager')
def view_logs():
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # 使用正确的列名排序
        cursor.execute("SELECT * FROM History_Log ORDER BY operate_time DESC")
        logs = cursor.fetchall()
    except Exception as e:
        logs = []
        flash(f'日志查询失败: {str(e)}', 'error')
    finally:
        conn.close()
    return render_template('logs.html', logs=logs)

# --- 7. 编辑司机信息 ---
@app.route('/edit_driver/<driver_id>', methods=('GET', 'POST'))
@login_required()
def edit_driver(driver_id):
    role = session.get('role')
    link_id = session.get('link_id')
    
    # 权限检查: Manager 可以编辑所有, Driver 只能编辑自己
    if role == 'driver' and link_id != driver_id:
        flash('权限拒绝: 您只能编辑自己的信息', 'error')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    if request.method == 'POST':
        new_name = request.form['name']
        new_phone = request.form['phone']
        new_license = request.form['license_level']
        
        try:
            # 司机不能自己改驾照等级
            if role == 'driver':
                cursor.execute("UPDATE Driver SET name = ?, phone = ? WHERE driver_id = ?",
                               (new_name, new_phone, driver_id))
            else:
                cursor.execute("UPDATE Driver SET name = ?, phone = ?, license_level = ? WHERE driver_id = ?",
                               (new_name, new_phone, new_license, driver_id))
            conn.commit()
            flash('司机信息更新成功', 'success')
            return redirect(url_for('index'))
        except Exception as e:
            flash(f'更新失败: {str(e)}', 'error')
    
    # 获取司机当前信息
    cursor.execute("SELECT driver_id, name, license_level, phone FROM Driver WHERE driver_id = ?", (driver_id,))
    driver = cursor.fetchone()
    conn.close()
    
    if not driver:
        flash('未找到该司机', 'error')
        return redirect(url_for('index'))
        
    return render_template('edit_driver.html', driver=driver)

# --- 8. 编辑运单状态 ---
@app.route('/edit_order/<order_id>', methods=('GET', 'POST'))
@login_required('manager')
def edit_order(order_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    if request.method == 'POST':
        new_status = request.form['status']
        mark_finished = request.form.get('mark_finished')
        
        try:
            if mark_finished == 'yes' or new_status == '已完成':
                cursor.execute("UPDATE Orders SET status = ?, finish_time = GETDATE() WHERE order_id = ?", 
                               (new_status, order_id))
            else:
                cursor.execute("UPDATE Orders SET status = ? WHERE order_id = ?", (new_status, order_id))
            conn.commit()
            flash(f'运单 {order_id} 状态已更新', 'success')
            return redirect(url_for('index'))
        except Exception as e:
            flash(f'更新失败: {str(e)}', 'error')
    
    cursor.execute("SELECT order_id, destination, status FROM Orders WHERE order_id = ?", (order_id,))
    order = cursor.fetchone()
    conn.close()
    
    if not order:
        flash('未找到运单', 'error')
        return redirect(url_for('index'))
        
    return render_template('edit_order.html', order=order)

# --- 9. 编辑车辆状态 ---
@app.route('/edit_vehicle/<plate_number>', methods=('GET', 'POST'))
@login_required('manager')
def edit_vehicle(plate_number):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    if request.method == 'POST':
        new_status = request.form['status']
        try:
            cursor.execute("UPDATE Vehicle SET status = ? WHERE plate_number = ?", 
                           (new_status, plate_number))
            conn.commit()
            flash(f'车辆 {plate_number} 状态已更新', 'success')
            return redirect(url_for('index'))
        except Exception as e:
            flash(f'更新失败: {str(e)}', 'error')
            
    cursor.execute("SELECT plate_number, status, max_weight, max_volume FROM Vehicle WHERE plate_number = ?", (plate_number,))
    vehicle = cursor.fetchone()
    conn.close()
    
    if not vehicle:
        flash('未找到车辆', 'error')
        return redirect(url_for('index'))

    return render_template('edit_vehicle.html', vehicle=vehicle)

if __name__ == '__main__':
    app.run(debug=True)