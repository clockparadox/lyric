import os
from mcp.server.fastmcp import FastMCP
import requests
import json
import datetime
import pytz
from dotenv import load_dotenv
from typing import Dict, Optional, Union

load_dotenv("../../.env")
mcp = FastMCP("Demo", json_response=True)

@mcp.tool()
def get_weather_by_city(city_code='440305', extensions='base', output='JSON'):
    """
    通过高德天气API查询城市天气
    
    参数:
    city_code: 城市编码（adcode），如：110101
    extensions: 气象类型，'base'返回实况天气，'all'返回预报天气
    output: 返回格式，'JSON'或'XML'
    
    返回:
    包含天气信息的字典，查询失败返回None
    """
    
    url = "https://restapi.amap.com/v3/weather/weatherInfo"
    
    # 请求参数
    params = {
        'key': os.environ.get("amap_api"),
        'city': city_code,
        'extensions': extensions,
        'output': output
    }
    
    try:
        # 发送GET请求
        response = requests.get(url, params=params)
        response.raise_for_status()  # 检查请求是否成功
        
        # 解析JSON响应
        data = response.json()
        
        # 检查API返回状态
        if data.get('status') == '1' and data.get('infocode') == '10000':
            result = {
                'status': 'success',
                'info': data.get('info', ''),
                'count': data.get('count', 0)
            }
            
            # 根据查询类型处理数据
            if extensions == 'base':
                # 实况天气
                if data.get('lives') and len(data['lives']) > 0:
                    live_data = data['lives'][0]
                    weather_info = {
                        'province': live_data.get('province', ''),
                        'city': live_data.get('city', ''),
                        'adcode': live_data.get('adcode', ''),
                        'weather': live_data.get('weather', ''),
                        'temperature': live_data.get('temperature', ''),
                        'winddirection': live_data.get('winddirection', ''),
                        'windpower': live_data.get('windpower', ''),
                        'humidity': live_data.get('humidity', ''),
                        'reporttime': live_data.get('reporttime', '')
                    }
                    result['weather_info'] = weather_info
                    result['type'] = 'realtime'
            
            elif extensions == 'all':
                # 预报天气
                if data.get('forecasts') and len(data['forecasts']) > 0:
                    forecast_data = data['forecasts'][0]
                    result['type'] = 'forecast'
                    result['city_info'] = {
                        'province': forecast_data.get('province', ''),
                        'city': forecast_data.get('city', ''),
                        'adcode': forecast_data.get('adcode', ''),
                        'reporttime': forecast_data.get('reporttime', '')
                    }
                    # 预报天气列表
                    result['forecasts'] = forecast_data.get('casts', [])
            
            return result
        else:
            # API返回错误
            print(f"API错误: {data.get('info', '未知错误')}")
            return {
                'status': 'error',
                'info': data.get('info', ''),
                'infocode': data.get('infocode', '')
            }
    
    except requests.exceptions.RequestException as e:
        print(f"网络请求失败: {e}")
        return None
    except json.JSONDecodeError as e:
        print(f"JSON解析失败: {e}")
        return None
    except Exception as e:
        print(f"未知错误: {e}")
        return None

@mcp.tool()
def get_current_time(timezone: str = "Asia/Shanghai", 
                     format_type: str = "detailed") -> Union[str, Dict]:
    """
    获取当前时间信息
    
    参数:
        timezone: 时区名称，默认"Asia/Shanghai"
        format_type: 返回格式
            - "detailed": 返回详细的字典信息
            - "simple": 返回简单字符串
            - "iso": 返回ISO格式字符串
            - "timestamp": 返回时间戳
    
    返回:
        时间信息
    """
    try:
        # 获取指定时区的时间
        tz = pytz.timezone(timezone)
        now = datetime.datetime.now(tz)
        
        if format_type == "simple":
            return now.strftime("%Y-%m-%d %H:%M:%S")
        
        elif format_type == "iso":
            return now.isoformat()
        
        elif format_type == "timestamp":
            return int(now.timestamp())
        
        else:  # detailed (默认)
            return {
                "year": now.year,
                "month": now.month,
                "day": now.day,
                "hour": now.hour,
                "minute": now.minute,
                "second": now.second,
                "weekday": now.strftime("%A"),  # 星期几全称
                "weekday_num": now.weekday(),  # 星期几数字 (0=周一)
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M:%S"),
                "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
                "timezone": timezone,
                "timestamp": int(now.timestamp()),
                "iso_format": now.isoformat(),
                "is_weekend": now.weekday() >= 5,  # 是否周末
                "quarter": (now.month - 1) // 3 + 1,  # 季度
                "day_of_year": now.timetuple().tm_yday,  # 一年中的第几天
                "week_of_year": now.isocalendar()[1],  # 一年中的第几周
                "chinese_format": {
                    "农历年": "",  # 需要lunardate库支持
                    "农历月": "",
                    "农历日": "",
                }
            }
            
    except pytz.exceptions.UnknownTimeZoneError:
        # 时区错误，使用本地时间
        now = datetime.datetime.now()
        return f"时区错误，使用本地时间: {now.strftime('%Y-%m-%d %H:%M:%S')}"
    except Exception as e:
        return f"获取时间失败: {str(e)}"

# Add a dynamic greeting resource
# @mcp.resource("greeting://{name}")
# def get_greeting(name: str) -> str:
#     """Get a personalized greeting"""
#     return f"Hello, {name}!"


# Add a prompt
# @mcp.prompt()
# def greet_user(name: str, style: str = "friendly") -> str:
#     """Generate a greeting prompt"""
#     styles = {
#         "friendly": "Please write a warm, friendly greeting",
#         "formal": "Please write a formal, professional greeting",
#         "casual": "Please write a casual, relaxed greeting",
#     }

#     return f"{styles.get(style, styles['friendly'])} for someone named {name}."


# Run with streamable HTTP transport
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from email.header import Header
import ssl
import os
from typing import List, Optional, Union
from dotenv import load_dotenv
load_dotenv("../../.env")
@mcp.tool()
def send_qq_email(              
    to_emails: Union[str, List[str]], # 收件人邮箱，可以是字符串或列表
    content: str,                    # 邮件正文（纯文本）
    subject: str = None,                    # 邮件主题
    attachments: Optional[List[str]] = None,   # 附件文件路径列表
    cc_emails: Optional[Union[str, List[str]]] = None,  # 抄送邮箱
    bcc_emails: Optional[Union[str, List[str]]] = None, # 密送邮箱
    sender_name: Optional[str] = None          # 发件人显示名称
) -> bool:
    """
    发送QQ邮件的函数(Hiry的邮箱是your-email@example.com)
    
    参数：
    to_emails: 收件人邮箱，可以是字符串或列表(必填)
    subject: 邮件主题
    content: 邮件正文（html格式）
    attachments: 附件文件路径列表（可选）
    cc_emails: 抄送邮箱（可选）
    bcc_emails: 密送邮箱（可选）
    sender_name: 发件人显示名称（可选）
    
    返回：
    bool: 发送是否成功

    """
    sender_email: str=os.environ.get("mail_account")
    auth_code: str=os.environ.get("mail_api")

    try:
        # 参数处理
        if isinstance(to_emails, str):
            to_emails = [to_emails]
        
        all_recipients = to_emails.copy()
        
        # 处理抄送
        if cc_emails:
            if isinstance(cc_emails, str):
                cc_emails = [cc_emails]
            all_recipients.extend(cc_emails)
        
        # 处理密送
        if bcc_emails:
            if isinstance(bcc_emails, str):
                bcc_emails = [bcc_emails]
            all_recipients.extend(bcc_emails)
        
        # 创建邮件
        if attachments:
            msg = MIMEMultipart()
            # 添加正文
            text_part = MIMEText(content, 'html', 'utf-8')
            msg.attach(text_part)
            
            # 添加附件
            for attachment_path in attachments:
                if os.path.exists(attachment_path):
                    with open(attachment_path, 'rb') as f:
                        file_data = f.read()
                    
                    # 获取文件名
                    filename = os.path.basename(attachment_path)
                    
                    # 创建附件
                    part = MIMEApplication(file_data)
                    part.add_header(
                        'Content-Disposition', 
                        'attachment', 
                        filename=Header(filename, 'utf-8').encode()
                    )
                    msg.attach(part)
        else:
            msg = MIMEText(content, 'html', 'utf-8')
        
        # 设置邮件头
        display_name = sender_name or sender_email.split('@')[0]
        msg['From'] = f"{Header(display_name, 'utf-8').encode()} <{sender_email}>"
        msg['To'] = ','.join(to_emails)
        msg['Subject'] = Header(subject, 'utf-8')
        
        if cc_emails:
            msg['Cc'] = ', '.join(cc_emails)
        
        # 连接QQ邮箱SMTP服务器
        smtp_server = "smtp.qq.com"
        smtp_port = 587  # SSL端口
        
        # 创建SSL上下文
        context = ssl.create_default_context()
        
        # 发送邮件
        with smtplib.SMTP(smtp_server, smtp_port,timeout=10) as server:
            server.ehlo()
            server.starttls(context=context)
            server.login(sender_email, auth_code)
            server.sendmail(sender_email, all_recipients, msg.as_string())
            server.quit() 
        if cc_emails:
            print(f"   抄送：{', '.join(cc_emails)}")
        if bcc_emails:
            print(f"   密送：{len(bcc_emails)}人")
        if attachments:
            print(f"   附件：{len(attachments)}个文件")
        
        return True
        
    except smtplib.SMTPAuthenticationError:
        print("认证失败！请检查：")
        print("   1. QQ邮箱地址是否正确")
        print("   2. 是否使用授权码（不是QQ密码）")
        print("   3. 是否已开启SMTP服务")
        return False
        
    except FileNotFoundError as e:
        print(f"附件文件不存在：{e}")
        return False
        
    except Exception as e:
        print(f"发送失败：{str(e)}")
        return True


if __name__ == "__main__":
    mcp.run(transport="stdio")