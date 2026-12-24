[Freepine user manual](README.md)

# Keep serial numbers safe

Freepine saves the serial numbers and the print history of a label in a second file beside it.
For `part.fpine`, that file is `part.fpine-state`. The next print continues from there.

**Always move, copy and back up the two files together.** Without the second file, the numbers
start again.

## Print the same label from more than one computer

Put both files in one shared folder, and open the label from that folder on each computer.

| Where the files are | Do two computers get different numbers? |
| --- | --- |
| A disk of this computer | Yes, also for two programs at the same time |
| A Windows or Samba share (SMB 2 or later) | Yes |
| An NFS share, version 4 | Yes |
| An NFS share, version 3 or earlier | Not always |
| A folder that a program copies between computers, such as Syncthing, OneDrive or Dropbox | **No** |
| A Git repository | **No** |

A program that copies files gives each computer its own copy. Two computers can then print the
same numbers before the copies meet. Use such a folder only if one computer prints the label.

If another computer is printing at the same moment, Freepine waits for up to 10 seconds. If it
says that another program is writing the file, try again.

## If Freepine warns you before it prints

| Message | What to do |
| --- | --- |
| No print history found for this label | This is normal for the first print. If you printed the label before, find its `-state` file and put it beside the label. Otherwise, check the first number and click **Print anyway**. |
| The print history has a damaged line | Compare the next number with your last printed label. Change **First number** if necessary, and then click **Print anyway**. Freepine warns only once. |
| The state file belongs to another label | Somebody copied or renamed a label in the file manager. Put the correct `-state` file beside the label, or choose **Start new history**. |
| Another program just used the same numbers | Nothing was printed. Look at **First number** and print again. |

## What the history says

- **Sent**: the print system took the job. Check the printer to be sure that the labels came out.
- **Failed**: the print system refused the job. Its numbers are not used again.
- **Unknown**: the print system did not answer, or Freepine stopped too early. The labels can
  still come out, so check the printer before you print again.
