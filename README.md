# Space Harvester

WindowsでX Spaceと通常のX投稿に含まれる音声を、自分用に保存・文字起こしする小さなツールです。

> [!IMPORTANT]
> 本ツールはXの非公式ツールであり、X Corp.とは関係ありません。保存する権利・許可のあるコンテンツにだけ使用してください。

- X URLを入力するだけで、Spaceか通常投稿メディアかを自動判定します。
- 終了済みSpaceはsegment単位で保存し、途中中断後は不足分だけを再取得します。
- 通常投稿は音声専用formatを優先し、最終的に`audio.m4a`を作成します。
- 文字起こしは既存のローカルGPU pipelineを共通利用し、完了済みchunkを再利用します。

## 必要環境

- Windows 10/11
- [uv](https://docs.astral.sh/uv/)（開発時またはexeビルド時）
- `ffmpeg` と `ffprobe` がPATH上にあること
- Xへアクセスできるネットワーク

GitHub Releaseのexeを使うだけなら`uv`は不要ですが、`ffmpeg`と`ffprobe`は別途必要です。文字起こしを使わない場合、CUDA環境は不要です。

GPU文字起こしを使う場合は、CUDA 12互換のcuBLAS / cuDNN runtimeが必要です。Phase 3Aで用意したruntimeが`%TEMP%\space-harvester-phase3a-cuda`にある場合、GUIは子プロセスへ自動で引き継ぎます。別の場所を使う場合は、GUI起動前に`SPACE_HARVESTER_CUDA_RUNTIME`へruntimeディレクトリを指定してください。

モデル・FFmpeg・CUDA DLL・Cookie・音声・文字起こし結果はリポジトリに含めません。

配布するexeはコード署名していないため、Windows SmartScreenが警告する場合があります。ダウンロード元とRelease記載のSHA-256を確認できない場合は実行しないでください。

## GUIを起動する

開発環境では次を実行します。

```powershell
uv run space-harvester-gui
```

GUIで指定できるのは、X URL、保存先、取得後の文字起こしの有無だけです。取得ロジックはGUIに複製せず、既存CLIを子プロセスとして呼び出します。

## exeを作成して起動する

GitHub Releaseから`SpaceHarvester.exe`をダウンロードするか、次のコマンドで自分用にビルドできます。

次を実行すると、単体起動用のGUI exeを生成します。

```powershell
.\scripts\build_exe.ps1
```

生成物は次です。

```text
dist\SpaceHarvester.exe
```

`SpaceHarvester.exe`をダブルクリックするとGUIが起動します。exe内部から行う音源取得・文字起こしも、同じexeをCLIモードで起動するため、GUIへ戻ることはありません。

初回ビルド時はPyInstallerが`uv`経由で取得されます。`dist/`と`build/`は生成物であり、Gitには追加しません。

## 対応するURL

- 終了済みX SpaceのURL
  - `https://x.com/i/spaces/SPACE_ID`
  - Spaceへの通常投稿URL
- 音声付き通常X投稿のURL
  - `https://x.com/account/status/POST_ID`

入力欄にURL以外の文字が混ざっていても、X URLが1件だけ明確に含まれる場合は抽出します。複数URLが含まれる場合は安全のためエラーにします。

## CLI

GUIと同じ取得・文字起こし処理はCLIからも実行できます。

```powershell
# X Spaceまたは通常投稿からaudio.m4aを作成
uv run space-harvester harvest "https://x.com/account/status/POST_ID" --output D:\Audio\harvests

# 中断したSpaceを同じURL・保存先で再開
uv run space-harvester harvest "https://x.com/i/spaces/SPACE_ID" --output D:\Audio\harvests --keep-work

# 保存済み音声を文字起こし
uv run space-harvester transcribe D:\Audio\harvests\2026-08-30_POST_ID
```

## 保存構造

```text
harvests/
└─ YYYY-MM-DD_<Space ID または Post ID>/
   ├─ metadata.json
   ├─ audio.m4a
   ├─ transcript.md                 # 文字起こしを実行した場合
   └─ work/
      ├─ playlist.m3u8              # Spaceの場合
      ├─ segments/                  # Spaceの場合
      └─ transcription/             # 文字起こしの再開情報
```

通常投稿の`metadata.json`には`source_type: "x_post_media"`、`post_id`、`media_id`を記録します。秘密情報や署名付きmedia URLは保存しません。

## 再開と負荷

Spaceは毎回fresh playlistを取得し、完了済みかつ空でないsegmentだけを再利用します。`.part`は完了扱いにしません。segmentは1本ずつ取得し、既定の帯域上限は1 MiB/sです。

通常投稿は最も品質の高いaudio-only formatを優先します。audio-only formatがない場合だけ、音声を含む動画formatから音声を抽出します。完成済みの`audio.m4a`と整合するmetadataがあれば、同じ投稿を再取得しません。

文字起こしは5分chunkごとに結果を保存します。中断後に同じharvestを再実行すると、完了済みchunkをskipします。

## 現在の制約

- X側の仕様変更、非公開投稿、認証が必要なコンテンツでは取得できない場合があります。
- Cookieやパスワードをアプリへ保存しません。
- live / sliding状態のSpace、画像投稿、複数メディア選択、動画保存は対象外です。
- `ffmpeg` / `ffprobe` とGPU文字起こし用CUDA runtimeは外部要件です。
- 文字起こしモデルは同梱しません。初回実行時はモデル取得のためネットワークと十分な空き容量が必要です。

## ライセンス

[MIT License](LICENSE)

調査・受入の記録は[PHASE0_REPORT.md](PHASE0_REPORT.md)、[PHASE2_REPORT.md](PHASE2_REPORT.md)、[PHASE3A_REPORT.md](PHASE3A_REPORT.md)、[PHASE3D_REPORT.md](PHASE3D_REPORT.md)を参照してください。
