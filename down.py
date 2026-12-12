from bilibili_api import video, sync, Credential, user
import asyncio
import os
from urllib.parse import parse_qs, urlparse
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
import time
from tqdm import tqdm

# 解析URL获取collection_id
def get_collection_id(url):
    parsed = urlparse(url)
    query_params = parse_qs(parsed.query)
    return query_params.get('sid', [None])[0]

def load_credentials():
    """从文件加载凭证"""
    try:
        if os.path.exists('bilibili_credentials.txt'):
            with open('bilibili_credentials.txt', 'r') as f:
                credentials = {}
                for line in f:
                    key, value = line.strip().split('=')
                    credentials[key] = value
                print("已从文件加载凭证")
                return credentials
    except Exception as e:
        print(f"读取凭证文件时出错: {str(e)}")
    return None

def save_credentials(credentials):
    """保存凭证到文件"""
    try:
        with open('bilibili_credentials.txt', 'w') as f:
            for key, value in credentials.items():
                f.write(f"{key}={value}\n")
        print("凭证已保存到文件")
    except Exception as e:
        print(f"保存凭证文件时出错: {str(e)}")

def get_bilibili_credentials():
    print("=== 开始获取B站凭证 ===")
    
    # 先尝试从文件加载凭证
    credentials = load_credentials()
    if credentials:
        while True:
            choice = input("检测到已保存的凭证，是否使用？(y/n): ").lower()
            if choice in ['y', 'n']:
                if choice == 'y':
                    return credentials
                break
            print("请输入 y 或 n")
    
    print("1. 正在初始化Chrome浏览器...")
    chrome_options = Options()
    driver = webdriver.Chrome(options=chrome_options)
    
    try:
        print("2. 正在访问B站首页...")
        driver.get("https://www.bilibili.com")
        print("3. 请在打开的浏览器中登录B站...")
        print("   您有20秒的时间完成登录操作...")
        time.sleep(20)  # 等待用户登录
        
        print("4. 开始获取cookies...")
        cookies = driver.get_cookies()
        credentials = {
            'sessdata': '',
            'bili_jct': '',
            'buvid3': ''
        }
        
        for cookie in cookies:
            if cookie['name'] == 'SESSDATA':
                credentials['sessdata'] = cookie['value']
                print("   - 已获取SESSDATA")
            elif cookie['name'] == 'bili_jct':
                credentials['bili_jct'] = cookie['value']
                print("   - 已获取bili_jct")
            elif cookie['name'] == 'buvid3':
                credentials['buvid3'] = cookie['value']
                print("   - 已获取buvid3")
        
        print("5. 凭证获取状态：")
        print(f"   - SESSDATA: {'已获取' if credentials['sessdata'] else '未获取'}")
        print(f"   - bili_jct: {'已获取' if credentials['bili_jct'] else '未获取'}")
        print(f"   - buvid3: {'已获取' if credentials['buvid3'] else '未获取'}")
        
        # 保存新获取的凭证
        save_credentials(credentials)
        return credentials
    
    except Exception as e:
        print(f"获取凭证时发生错误: {str(e)}")
        raise e
    
    finally:
        print("6. 正在关闭浏览器...")
        driver.quit()
        print("=== 凭证获取流程结束 ===")

# 下载视频的异步函数
async def download_video(bvid, title, index, total):
    try:
        # 创建视频对象
        v = video.Video(bvid=bvid)
        # 获取视频下载链接
        download_url = await v.get_download_url(0)
        video_url = download_url['dash']['video'][0]['baseUrl']
        audio_url = download_url['dash']['audio'][0]['baseUrl']
        
        # 创建下载目录
        if not os.path.exists('downloads'):
            os.makedirs('downloads')
            print("创建下载目录: downloads/")
        
        # 处理文件名中的非法字符
        title = "".join(c for c in title if c.isalnum() or c in (' ', '-', '_'))
        final_path = f'downloads/{title}.mp4'
        
        # 如果文件已存在，跳过下载
        if os.path.exists(final_path):
            print(f'文件已存在，跳过: {title}')
            return
        
        print(f'[{index}/{total}] 正在下载: {title}')
        print(f'保存路径: {os.path.abspath(final_path)}')
        
        # 使用ffmpeg下载并合并视频，添加进度条
        with tqdm(total=100, desc="下载进度", ncols=100) as pbar:
            # 使用ffmpeg下载并合并视频
            cmd = f'ffmpeg -i "{video_url}" -i "{audio_url}" -c:v copy -c:a aac "{final_path}" -y'
            process = os.popen(cmd + " 2>&1")
            
            # 监控ffmpeg输出以更新进度条
            for line in process:
                if 'time=' in line:
                    try:
                        time_str = line.split('time=')[1].split()[0]
                        h, m, s = map(float, time_str.split(':'))
                        progress = int((h * 3600 + m * 60 + s) / 10 * 100)
                        pbar.n = min(progress, 100)
                        pbar.refresh()
                    except:
                        continue
            
            pbar.n = 100
            pbar.refresh()
        
        # 验证文件是否成功下载
        if os.path.exists(final_path) and os.path.getsize(final_path) > 0:
            print(f'✓ 下载完成: {title}')
            print(f'文件大小: {os.path.getsize(final_path) / 1024 / 1024:.2f}MB')
        else:
            raise Exception("文件下载失败或文件大小为0")
            
    except Exception as e:
        print(f'× 下载失败: {title}')
        print(f'错误信息: {str(e)}')
        print(f'视频地址: {video_url}')
        print(f'音频地址: {audio_url}')
        print("请检查ffmpeg是否正确安装，可以在命令行运行 'ffmpeg -version' 进行验证")

async def get_collection_videos(credential, collection_id):
    print("4. 开始获取合集视频列表...")
    try:
        # 创建用户对象
        u = user.User(uid=625746694, credential=credential)
        
        # 获取用户频道列表
        channel_list = await u.get_channel_list()
        
        # 从channel_list中获取seasons_list
        seasons_list = channel_list['items_lists'].get('seasons_list', [])
        
        # 打印所有合集信息
        print("\n=== 所有合集列表 ===")
        for season in seasons_list:
            season_meta = season['meta']
            print(f"合集ID: {season_meta.get('season_id')}")
            print(f"合集标题: {season_meta.get('name')}")
            print(f"视频数量: {season_meta.get('total')}")
            print("-" * 30)
        
        # 遍历seasons_list查找匹配的合集
        for season in seasons_list:
            if str(season['meta'].get('season_id', '')) == str(collection_id):
                videos = []
                total_videos = season['meta'].get('total', 0)
                print(f"找到合集，共有 {total_videos} 个视频")
                
                # 计算需要的页数
                page_size = 20  # B站API默认每页20个视频
                total_pages = (total_videos + page_size - 1) // page_size
                
                # 解析season中的视频信息
                if 'archives' in season:
                    for video_info in season['archives']:
                        videos.append({
                            'bvid': video_info['bvid'],
                            'title': video_info['title']
                        })
                        print(f"找到视频：{video_info['title']} (BV号：{video_info['bvid']})")
                
                print(f"成功获取到 {len(videos)} 个视频")
                return videos
                
        print(f"未找到ID为{collection_id}的合集")
        return []
        
    except Exception as e:
        print(f"获取合集视频列表时发生错误: {str(e)}")
        if 'channel_list' in locals():
            print("调试信息 - channel_list 结构:")
            print(channel_list)
        raise e

async def main():
    print("=== 程序开始执行 ===")
    url = "https://space.bilibili.com/625746694/channel/collectiondetail?sid=3632835&spm_id_from=333.788.0.0"
    
    print("1. 正在解析合集ID...")
    collection_id = get_collection_id(url)
    if not collection_id:
        print("错误：无法获取合集ID")
        return
    print(f"   - 获取到合集ID: {collection_id}")
    
    print("2. 开始获取B站凭证...")
    credentials = get_bilibili_credentials()
    credential = Credential(
        sessdata=credentials['sessdata'],
        bili_jct=credentials['bili_jct'],
        buvid3=credentials['buvid3']
    )
    print("3. 凭证获取完成")
    
    # 获取合集中的所有视频
    videos = await get_collection_videos(credential, collection_id)
    
    print("5. 开始下载视频...")
    for index, video_info in enumerate(videos, 1):
        await download_video(video_info['bvid'], video_info['title'], index, len(videos))
    
    print("\n6. 所有视频下载完成！")

if __name__ == "__main__":
    print("=== 程序初始化 ===")
    asyncio.run(main())
    print("=== 程序执行完毕 ===")